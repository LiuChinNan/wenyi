"""对话渲染（dialog_render）的离线测试。

覆盖四件事：说话人取值、台詞判定（整段引号）、泡泡 DOM 形状与匿名标记、
相邻同说话人的合併。全部确定性，零 LLM、零 I/O。
"""

from __future__ import annotations

import unittest

from bs4 import BeautifulSoup

from trans_novel.assemble.dialog_render import (
    DIALOG_ANON_CLASS,
    DIALOG_CLASS,
    DIALOG_NAME_CLASS,
    bubble_groups,
    dialog_fieldset,
    dialog_speaker,
    is_bubble_text,
    merge_adjacent_bubbles,
    wrap_dialog_fieldset,
)


class DialogSpeakerTest(unittest.TestCase):
    def test_missing_meta_gives_empty(self) -> None:
        self.assertEqual(dialog_speaker(None), "")
        self.assertEqual(dialog_speaker({}), "")

    def test_non_string_speaker_gives_empty(self) -> None:
        # state 可被人工编辑；非字串不能洩漏成 "None" 之类的字面值。
        self.assertEqual(dialog_speaker({"speaker": None}), "")
        self.assertEqual(dialog_speaker({"speaker": 123}), "")

    def test_speaker_stripped(self) -> None:
        self.assertEqual(dialog_speaker({"speaker": "  菜実 "}), "菜実")


class IsBubbleTextTest(unittest.TestCase):
    """泡泡 ⟺ 整段被一對引號包住（2026-11-01 主上定案，唯一閘門）。"""

    def test_closed_pairs(self) -> None:
        self.assertTrue(is_bubble_text("「你好」"))
        self.assertTrue(is_bubble_text("『秦嘉山〜』"))

    def test_leading_and_trailing_whitespace_ignored(self) -> None:
        self.assertTrue(is_bubble_text("　　「你好」　\n"))

    def test_open_quote_without_close_is_not_bubble(self) -> None:
        # 引號沒收 → 可能跨段台詞，寧可留在正文也不要半開的框。
        self.assertFalse(is_bubble_text("「你好"))

    def test_narration_with_inner_quote_is_not_bubble(self) -> None:
        self.assertFalse(is_bubble_text("接着她「嗯嗯」了一声。"))
        self.assertFalse(is_bubble_text("他说「走吧」然后离开"))

    def test_speaker_only_paragraph_is_not_bubble(self) -> None:
        # 說話人不參與判定：有 speaker 但正文不是台詞 → 不上泡泡。
        self.assertFalse(is_bubble_text("她喘着气"))

    def test_mismatched_pair_is_not_bubble(self) -> None:
        self.assertFalse(is_bubble_text("「你好』"))

    def test_empty_and_single_char(self) -> None:
        self.assertFalse(is_bubble_text(""))
        self.assertFalse(is_bubble_text("「"))
        self.assertFalse(is_bubble_text("   "))


class BubbleGroupsTest(unittest.TestCase):
    """相邻同（非空）说话人才合併；匿名不合併。"""

    def test_same_speaker_consecutive_merges(self) -> None:
        groups = bubble_groups([("菜実", True), ("菜実", True), ("菜実", True)])
        self.assertEqual(groups, [("菜実", [0, 1, 2])])

    def test_speaker_change_breaks_group(self) -> None:
        groups = bubble_groups([("菜実", True), ("駿馬", True)])
        self.assertEqual(groups, [("菜実", [0]), ("駿馬", [1])])

    def test_narration_between_breaks_group(self) -> None:
        groups = bubble_groups([("菜実", True), ("", False), ("菜実", True)])
        self.assertEqual(groups, [("菜実", [0]), ("菜実", [2])])

    def test_anonymous_bubbles_stay_separate(self) -> None:
        groups = bubble_groups([("", True), ("", True)])
        self.assertEqual(groups, [("", [0]), ("", [1])])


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


class DialogFieldsetStringTest(unittest.TestCase):
    """字串版与 DOM 版共用 class 判定，形状必须一致。"""

    def test_labeled_shape(self) -> None:
        html = dialog_fieldset("菜実", ["<p>「你好」</p>", "<p>「再見」</p>"])
        self.assertTrue(html.startswith(f'<fieldset class="{DIALOG_CLASS}">'))
        self.assertIn(f'<legend class="{DIALOG_NAME_CLASS}" title="菜実">菜実</legend>', html)
        self.assertEqual(html.count("<p>"), 2)

    def test_anonymous_shape(self) -> None:
        html = dialog_fieldset("", ["<p>「你好」</p>"])
        self.assertIn(f"{DIALOG_CLASS} {DIALOG_ANON_CLASS}", html)
        self.assertNotIn("<legend", html)

    def test_empty_blocks_give_empty_string(self) -> None:
        self.assertEqual(dialog_fieldset("菜実", []), "")


class MergeAdjacentBubblesTest(unittest.TestCase):
    """模板回填路径：先各自包，再把相邻同说话人的合併成一个 fieldset。"""

    def test_same_speaker_merges_into_one_fieldset(self) -> None:
        soup = BeautifulSoup(
            '<body><fieldset class="tn-dlg"><legend class="tn-dlg-name">菜実</legend>'
            "<p>「甲」</p></fieldset>"
            '<fieldset class="tn-dlg"><legend class="tn-dlg-name">菜実</legend>'
            "<p>「乙」</p></fieldset></body>",
            "html.parser",
        )
        self.assertEqual(merge_adjacent_bubbles(soup), 1)
        fieldsets = soup.find_all("fieldset")
        self.assertEqual(len(fieldsets), 1)
        self.assertEqual(len(fieldsets[0].find_all("legend")), 1)
        self.assertEqual([p.get_text() for p in fieldsets[0].find_all("p")], ["「甲」", "「乙」"])

    def test_different_speaker_not_merged(self) -> None:
        soup = BeautifulSoup(
            '<body><fieldset class="tn-dlg"><legend class="tn-dlg-name">菜実</legend>'
            "<p>「甲」</p></fieldset>"
            '<fieldset class="tn-dlg"><legend class="tn-dlg-name">駿馬</legend>'
            "<p>「乙」</p></fieldset></body>",
            "html.parser",
        )
        self.assertEqual(merge_adjacent_bubbles(soup), 0)
        self.assertEqual(len(soup.find_all("fieldset")), 2)

    def test_anonymous_not_merged(self) -> None:
        soup = BeautifulSoup(
            '<body><fieldset class="tn-dlg tn-dlg--anon"><p>「甲」</p></fieldset>'
            '<fieldset class="tn-dlg tn-dlg--anon"><p>「乙」</p></fieldset></body>',
            "html.parser",
        )
        self.assertEqual(merge_adjacent_bubbles(soup), 0)

    def test_card_between_bubbles_blocks_merge(self) -> None:
        soup = BeautifulSoup(
            '<body><fieldset class="tn-dlg"><legend class="tn-dlg-name">菜実</legend>'
            "<p>「甲」</p></fieldset>"
            '<blockquote class="tn-note">卡</blockquote>'
            '<fieldset class="tn-dlg"><legend class="tn-dlg-name">菜実</legend>'
            "<p>「乙」</p></fieldset></body>",
            "html.parser",
        )
        self.assertEqual(merge_adjacent_bubbles(soup), 0)
        self.assertEqual(len(soup.find_all("fieldset")), 2)

    def test_source_block_moves_with_paragraph(self) -> None:
        soup = BeautifulSoup(
            '<body><fieldset class="tn-dlg"><legend class="tn-dlg-name">菜実</legend>'
            '<p class="tn-source">「甲原文」</p><p>「甲」</p></fieldset>'
            '<fieldset class="tn-dlg"><legend class="tn-dlg-name">菜実</legend>'
            '<p class="tn-source">「乙原文」</p><p>「乙」</p></fieldset></body>',
            "html.parser",
        )
        merge_adjacent_bubbles(soup)
        merged = soup.find("fieldset")
        self.assertEqual(
            [p.get_text() for p in merged.find_all("p")], ["「甲原文」", "「甲」", "「乙原文」", "「乙」"]
        )
