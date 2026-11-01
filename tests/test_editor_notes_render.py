"""编者注记渲染（editor_notes_render）的离线测试。

覆盖：可见性过滤（总闸/分闸/捏造 quote）、txt 行内渲染、epub 脚注计划
（noteref/aside/编号/cont 归并）、零注记字节级回归、store 级 txt/epub 集成。
全部确定性，零 LLM。
"""

from __future__ import annotations

import os
import tempfile
import unittest
import zipfile

from bs4 import BeautifulSoup

from tests.sample_data import write_sample_txt
from trans_novel.agents.editor_notes import EditorNote
from trans_novel.assemble.editor_notes_render import (
    chapter_note_cards,
    chapter_paragraph_note_text,
    epub_note_cards_by_anchor,
    note_card_markup,
    render_notes_for_segment,
    visible_notes,
)
from trans_novel.assemble.html_renderer import _render_paragraph_html, _render_segments_html
from trans_novel.assemble.writer import assemble
from trans_novel.ingest.models import Chapter, Segment
from trans_novel.ingest.segmenter import load_document
from trans_novel.pipeline.runstore import RunStore

_LANG = {"kind": "lang_teaching", "preset": "preset_translator_master", "at": "segment_end"}
_R18 = {"kind": "r18_supplement", "preset": "preset_R18_female_master", "at": "segment_end"}
_ALL = frozenset({"lang_teaching", "r18_supplement"})


def _seg(index: int, source: str, target: str, notes: list[dict] | None = None) -> Segment:
    seg = Segment(index=index, source=source, target=target)
    if notes is not None:
        seg.meta["editor_notes"] = notes
    return seg


def _note(kind_pack: dict, quote: str, text: str) -> dict:
    return {**kind_pack, "quote": quote, "text": text}


class VisibleNotesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.seg = _seg(
            0,
            "彼女は息を切らしていた",
            "她喘着气",
            [
                _note(_LANG, "息を切ら", "「息を切らす」是惯用语，字面为呼吸中断。"),
                _note(_R18, "彼女", "此处描写可补充女性生理反应背景。"),
            ],
        )

    def test_master_off_renders_nothing(self) -> None:
        self.assertEqual(visible_notes(self.seg, frozenset()), [])
        self.assertEqual(render_notes_for_segment(self.seg, None), "")

    def test_disabled_preset_kind_filtered(self) -> None:
        notes = visible_notes(self.seg, frozenset({"lang_teaching"}))
        self.assertEqual([n.kind for n in notes], ["lang_teaching"])
        out = render_notes_for_segment(self.seg, frozenset({"lang_teaching"}))
        self.assertIn("〔編注：", out)
        self.assertNotIn("〔編補：", out)

    def test_both_kinds_ordered(self) -> None:
        out = render_notes_for_segment(self.seg, _ALL)
        self.assertLess(out.index("〔編注："), out.index("〔編補："))

    def test_fabricated_quote_dropped(self) -> None:
        seg = _seg(0, "原文没有的东西", "译文", [_note(_LANG, "捏造引例", "说明")])
        self.assertEqual(visible_notes(seg, _ALL), [])

    def test_unknown_format_fail_loud(self) -> None:
        with self.assertRaises(ValueError):
            render_notes_for_segment(self.seg, _ALL, fmt="pdf")


class ParagraphAlignmentTest(unittest.TestCase):
    def test_notes_align_with_merged_paragraphs(self) -> None:
        ch = Chapter(
            index=0,
            segments=[
                _seg(0, "第一段原文", "第一段译文"),
                _seg(1, "第二段原文", "第二段译文", [_note(_LANG, "第二段", "第二段注")]),
            ],
        )
        texts = chapter_paragraph_note_text(ch, _ALL)
        self.assertEqual(len(texts), 2)
        self.assertEqual(texts[0], "")
        self.assertEqual(texts[1], "〔編注：第二段注〕")

    def test_empty_kinds_all_empty(self) -> None:
        ch = Chapter(
            index=0,
            segments=[_seg(0, "原文", "译文", [_note(_LANG, "原文", "注")])],
        )
        self.assertEqual(chapter_note_cards(ch, frozenset()), [""])

    def test_cards_align_with_merged_paragraphs(self) -> None:
        ch = Chapter(
            index=0,
            segments=[
                _seg(0, "第一段原文", "第一段译文"),
                _seg(1, "第二段原文", "第二段译文", [_note(_LANG, "第二段", "第二段注")]),
            ],
        )
        cards = chapter_note_cards(ch, _ALL)
        self.assertEqual(len(cards), 2)
        self.assertEqual(cards[0], "")
        self.assertIn("第二段注", cards[1])
        self.assertIn("tn-note--lang_teaching", cards[1])


class EpubNoteCardsTest(unittest.TestCase):
    def test_cards_per_anchor_with_quote_label(self) -> None:
        segs = [
            _seg(0, "甲原文", "甲译文", [_note(_LANG, "甲", "甲注")]),
            _seg(1, "乙原文", "乙译文"),
            _seg(2, "丙原文", "丙译文", [_note(_R18, "丙", "丙注")]),
        ]
        segs[0].anchor = "a0"
        segs[2].anchor = "a2"
        cards = epub_note_cards_by_anchor(segs, _ALL)
        self.assertEqual(set(cards), {"a0", "a2"})
        self.assertEqual(cards["a0"].count("tn-note--"), 1)
        self.assertIn("tn-note--lang_teaching", cards["a0"])
        self.assertIn("【編注】", cards["a0"])
        self.assertIn("甲注", cards["a0"])
        # 卡片是 blockquote（外層正文 + 巢狀引例補充），不是行內 sup。
        self.assertEqual(cards["a0"].count("<blockquote"), 2)
        self.assertIn('class="tn-note-supplement"', cards["a0"])
        # 引文標籤依 preset 輸入面分派（2026-11-01 主上定案）：
        # source-based → 「原文」；tgt-only → 「引文」。
        self.assertIn("（原文：「甲」）", cards["a0"])
        self.assertIn("（引文：「丙」）", cards["a2"])

    def test_card_without_quote_has_no_supplement(self) -> None:
        # quote 空字串在 validate_editor_notes 就被擋掉（反捏造閘），所以這條走
        # 直接呼叫 markup 產生器，驗證形狀而非驗證資料流。
        note = EditorNote(
            kind="lang_teaching", preset="preset_translator_master", quote="", text="無引文注"
        )
        markup = note_card_markup(note)
        self.assertEqual(markup.count("<blockquote"), 1)
        self.assertNotIn("tn-note-supplement", markup)
        self.assertIn("無引文注", markup)

    def test_cont_notes_merge_into_previous_anchor(self) -> None:
        head = _seg(0, "前半", "前半译文")
        head.anchor = "a0"
        cont = _seg(1, "后半", "后半译文", [_note(_LANG, "后半", "续段注")])
        cont.cont = True
        cards = epub_note_cards_by_anchor([head, cont], _ALL)
        self.assertEqual(set(cards), {"a0"})
        self.assertIn("续段注", cards["a0"])

    def test_no_notes_is_empty(self) -> None:
        segs = [_seg(0, "原文", "译文", [_note(_LANG, "原文", "注")])]
        segs[0].anchor = "a0"
        self.assertTrue(epub_note_cards_by_anchor(segs, _ALL))
        self.assertEqual(epub_note_cards_by_anchor(segs, frozenset()), {})


class ParagraphHtmlRegressionTest(unittest.TestCase):
    """`_render_paragraph_html` 只出未包裹的塊；泡泡與卡片由呼叫方決定（2026-11-01）。"""

    @staticmethod
    def _blocks(kind: str = "text", **kwargs) -> list[str]:
        kwargs.setdefault("bilingual", False)
        kwargs.setdefault("order", "target_first")
        return _render_paragraph_html(kind, "译文", "原文", **kwargs)

    def test_returns_single_block_without_wrapper(self) -> None:
        self.assertEqual(self._blocks(), ["<p>译文</p>"])

    def test_no_bubble_or_card_markup_inside(self) -> None:
        html = "".join(self._blocks())
        self.assertNotIn("<fieldset", html)
        self.assertNotIn("tn-note", html)

    def test_heading_uses_heading_tag(self) -> None:
        blocks = self._blocks("heading")
        self.assertTrue(blocks[0].startswith("<h1>"))
        self.assertTrue(blocks[0].endswith("</h1>"))

    def test_bilingual_pair_order(self) -> None:
        blocks = self._blocks(bilingual=True)
        self.assertEqual(len(blocks), 2)
        self.assertEqual(blocks[0], "<p>译文</p>")
        self.assertIn("tn-source", blocks[1])

    def test_heading_never_gets_source_block(self) -> None:
        blocks = self._blocks("heading", bilingual=True)
        self.assertEqual(len(blocks), 1)


class StripIndentTest(unittest.TestCase):
    """譯文前導全角空格輸出層剝除（2026-11-01 主上定案：state 不動）。

    實測缺口 bookA 4141 個 <p> 有 4 個殘留；不剝會與 tn-narration-style 的
    text-indent: 1em 疊成 2em。
    """

    @staticmethod
    def _html(**kwargs) -> str:
        kwargs.setdefault("bilingual", False)
        kwargs.setdefault("order", "target_first")
        return "".join(_render_paragraph_html("text", "　……。", "……。", **kwargs))

    def test_rebuild_path_strips(self) -> None:
        self.assertIn("<p>……。</p>", self._html())
        self.assertNotIn("<p>　", self._html())

    def test_rebuild_path_default_noop_for_non_indent(self) -> None:
        # 非　開頭原樣：連半形空白都不動（縮排語意只認全角空格）
        html = "".join(
            _render_paragraph_html("text", " Nice boat.", "Ｎｉ", bilingual=False, order="target_first")
        )
        self.assertIn("<p> Nice boat.</p>", html)

    def test_tier_template_path_strips_only_when_flag_on(self) -> None:
        template = '<body><p data-tn-id="a"></p></body>'
        seg = _seg(0, "……。原文", "　……。譯文")
        seg.anchor = "a"
        seg.kind = "text"
        on = _render_segments_html(template, [seg], strip_indent=True)
        off = _render_segments_html(template, [seg])
        self.assertIn("<p>……。譯文</p>", on)
        self.assertNotIn("<p>　", on)
        # 普通 HTML 匯出（flag 關）維持原樣 —— 輸出不變契約
        self.assertIn("<p>　……。譯文</p>", off)
        self.assertNotIn("<p>……。譯文</p>", off)

    def test_tier_template_path_strips_identity_paragraphs(self) -> None:
        """譯文==原文的段落不回填，但原書自己的 `　` 前導仍該剝（實測 bookA 4 段）。"""
        template = '<body><p data-tn-id="a">　Nice boat.<span class="upr">☆</span></p></body>'
        seg = _seg(0, "　Nice boat.", "　Nice boat.")
        seg.anchor = "a"
        seg.kind = "text"
        on = _render_segments_html(template, [seg], strip_indent=True)
        off = _render_segments_html(template, [seg])
        self.assertIn('<p>Nice boat.<span class="upr">☆</span></p>', on)
        # flag 關（普通 HTML 匯出）維持原樣
        self.assertIn('<p>　Nice boat.<span class="upr">☆</span></p>', off)


class StoreAssembleIntegrationTest(unittest.TestCase):
    """txt 输入的 store 级集成：注记开/关与双语只挂译文侧。"""

    def _store_with_notes(self, directory: str) -> tuple[RunStore, str]:
        txt = os.path.join(directory, "in.txt")
        write_sample_txt(txt)
        store = RunStore(os.path.join(directory, "state"))
        document = load_document(txt, "ja", "zh")
        manifest = store.stage_document(document)
        for chapter_meta in manifest["chapters"]:
            chapter = store.load_chapter(chapter_meta["index"])
            for segment in chapter.segments:
                if not segment.source.strip():
                    continue
                segment.target = f"译文{chapter.index}-{segment.index}"
                segment.meta["editor_notes"] = [
                    _note(_LANG, segment.source[:2], f"教学注{segment.index}"),
                    _note(_R18, segment.source[:2], f"补充注{segment.index}"),
                ]
            store.save_chapter(chapter)
        manifest["initialized"] = True
        store.save_manifest(manifest)
        return store, txt

    def test_txt_notes_on_and_off(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store, txt = self._store_with_notes(directory)
            on_path = assemble(
                store, txt, out_format="txt", editor_note_kinds=_ALL, about_page=False
            )
            with open(on_path, encoding="utf-8") as f:
                on_text = f.read()
            self.assertIn("〔編注：教学注", on_text)
            self.assertIn("〔編補：补充注", on_text)

            off_path = assemble(store, txt, out_format="txt", about_page=False)
            with open(off_path, encoding="utf-8") as f:
                off_text = f.read()
            self.assertNotIn("〔編注", off_text)
            self.assertNotIn("〔編補", off_text)

            lean_path = assemble(
                store,
                txt,
                out_format="txt",
                editor_note_kinds=frozenset({"lang_teaching"}),
                about_page=False,
            )
            with open(lean_path, encoding="utf-8") as f:
                lean_text = f.read()
            self.assertIn("〔編注：", lean_text)
            self.assertNotIn("〔編補：", lean_text)

    def test_txt_bilingual_notes_only_on_target_side(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store, txt = self._store_with_notes(directory)
            out = assemble(
                store,
                txt,
                out_format="txt",
                bilingual=True,
                editor_note_kinds=_ALL,
                about_page=False,
            )
            with open(out, encoding="utf-8") as f:
                text = f.read()
            # 每段两条注记；若原文侧也挂注会翻倍。
            self.assertEqual(text.count("〔編注："), text.count("〔編補："))

    def test_epub_rebuild_cards_and_off_regression(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store, txt = self._store_with_notes(directory)
            on_path = assemble(
                store, txt, out_format="epub", editor_note_kinds=_ALL, about_page=False
            )
            with zipfile.ZipFile(on_path) as zf:
                xhtml = "\n".join(
                    zf.read(name).decode("utf-8")
                    for name in zf.namelist()
                    if name.endswith(".xhtml")
                )
            # 腳註機制整套退役（2026-11-01 主上定案：內縮卡片取代，不是並存）
            self.assertNotIn('epub:type="noteref"', xhtml)
            self.assertNotIn('epub:type="footnote"', xhtml)
            self.assertNotIn("<aside", xhtml)
            # 改為行內卡片
            self.assertIn("tn-note--lang_teaching", xhtml)
            self.assertIn("tn-note-supplement", xhtml)
            # 卡片不得落在 <p> 內
            soup = BeautifulSoup(xhtml, "html.parser")
            self.assertFalse(any(p.find("blockquote") for p in soup.find_all("p")))
            # 排版基線（首行縮排）有注入
            self.assertIn("tn-narration-style", xhtml)

            off_path = assemble(store, txt, out_format="epub", about_page=False)
            with zipfile.ZipFile(off_path) as zf:
                off_xhtml = "\n".join(
                    zf.read(name).decode("utf-8")
                    for name in zf.namelist()
                    if name.endswith(".xhtml")
                )
            # 注記層歸零 = 無卡片標記、無卡片樣式
            self.assertNotIn("tn-note--", off_xhtml)
            self.assertNotIn("tn-note-style", off_xhtml)
            # 泡泡只看資料：樣本 txt 的譯文沒有「整段引號」的台詞 → 零泡泡。
            # （泡泡本身由 test_dialog_render 的單元測試與真實書驗證覆蓋。）
            self.assertNotIn("<fieldset", off_xhtml)
            # 排版基線不受注記開關影響（R14）
            self.assertIn("tn-narration-style", off_xhtml)



if __name__ == "__main__":
    unittest.main()
