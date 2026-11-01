"""对话渲染（dialog_render）的离线测试。

覆盖三件事：说话人取值、引号补位判定（匿名对话）、泡泡 DOM 包裹形状。
全部确定性，零 LLM、零 I/O。
"""

from __future__ import annotations

import unittest

from bs4 import BeautifulSoup

from trans_novel.assemble.dialog_render import (
    DIALOG_ANON_CLASS,
    DIALOG_CLASS,
    DIALOG_NAME_CLASS,
    dialog_speaker,
    is_dialogue_text,
    wrap_dialog_fieldset,
)


class DialogSpeakerTest(unittest.TestCase):
    def test_missing_meta_gives_empty(self) -> None:
        self.assertEqual(dialog_speaker(None), "")
        self.assertEqual(dialog_speaker({}), "")

    def test_non_string_speaker_gives_empty(self) -> None:
        # state 可被人工编辑；非字串不能洩漏成 "None" 之類的字面值。
        self.assertEqual(dialog_speaker({"speaker": None}), "")
        self.assertEqual(dialog_speaker({"speaker": 123}), "")

    def test_speaker_stripped(self) -> None:
        self.assertEqual(dialog_speaker({"speaker": "  菜実 "}), "菜実")


class IsDialogueTextTest(unittest.TestCase):
    def test_open_marks(self) -> None:
        self.assertTrue(is_dialogue_text("「你好」"))
        self.assertTrue(is_dialogue_text("『秦嘉山〜』"))

    def test_leading_whitespace_and_fullwidth_space(self) -> None:
        # 日文小說的對話段常以全角空白縮排開頭。
        self.assertTrue(is_dialogue_text("　　「你好」"))
        self.assertTrue(is_dialogue_text("\n「你好」"))

    def test_mid_sentence_quote_is_narration(self) -> None:
        self.assertFalse(is_dialogue_text("他说「走吧」然后离开。"))

    def test_empty_and_non_dialogue(self) -> None:
        self.assertFalse(is_dialogue_text(""))
        self.assertFalse(is_dialogue_text("   "))
        self.assertFalse(is_dialogue_text("她喘着气"))


def _soup(html: str = "<body><p>译文</p><p>译文2</p></body>") -> tuple[BeautifulSoup, list]:
    soup = BeautifulSoup(html, "html.parser")
    return soup, soup.find_all("p")


class WrapDialogFieldsetTest(unittest.TestCase):
    def test_labeled_bubble_puts_legend_first(self) -> None:
        soup, (first, second) = _soup()
        fieldset = wrap_dialog_fieldset(soup, [first], "菜実")
        assert fieldset is not None
        self.assertEqual(fieldset.name, "fieldset")
        self.assertEqual(fieldset["class"], [DIALOG_CLASS])
        children = [child.name for child in fieldset.find_all(recursive=False)]
        self.assertEqual(children, ["legend", "p"])
        legend = fieldset.find("legend")
        self.assertEqual(legend["class"], [DIALOG_NAME_CLASS])
        self.assertEqual(legend.get_text(), "菜実")
        self.assertEqual(legend["title"], "菜実")

    def test_anonymous_bubble_has_no_legend(self) -> None:
        soup, (first, _second) = _soup()
        fieldset = wrap_dialog_fieldset(soup, [first], "   ")
        assert fieldset is not None
        self.assertIn(DIALOG_ANON_CLASS, fieldset["class"])
        self.assertIsNone(fieldset.find("legend"))

    def test_two_blocks_keep_order(self) -> None:
        soup = BeautifulSoup("<body><p>甲</p><p>乙</p></body>", "html.parser")
        first, second = soup.find_all("p")
        fieldset = wrap_dialog_fieldset(soup, [second, first], "菜実")
        assert fieldset is not None
        texts = [p.get_text() for p in fieldset.find_all("p")]
        self.assertEqual(texts, ["乙", "甲"])

    def test_empty_blocks_returns_none(self) -> None:
        soup, _ = _soup()
        self.assertIsNone(wrap_dialog_fieldset(soup, [], "菜実"))

    def test_speaker_is_escaped_once(self) -> None:
        soup, (first, _) = _soup()
        fieldset = wrap_dialog_fieldset(soup, [first], "A&B")
        assert fieldset is not None
        legend = fieldset.find("legend")
        self.assertEqual(legend.get_text(), "A&B")
        self.assertNotIn("&amp;amp;", str(fieldset))
