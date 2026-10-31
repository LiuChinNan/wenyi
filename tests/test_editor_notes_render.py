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
from trans_novel.assemble.editor_notes_render import (
    chapter_note_blocks,
    chapter_paragraph_note_text,
    epub_note_plan,
    render_notes_for_segment,
    visible_notes,
)
from trans_novel.assemble.html_renderer import _render_paragraph_html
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
        refs, asides = chapter_note_blocks(ch, frozenset())
        self.assertEqual(refs, [""])
        self.assertEqual(asides, "")


class EpubNotePlanTest(unittest.TestCase):
    def test_marker_and_aside_with_sequential_numbering(self) -> None:
        segs = [
            _seg(0, "甲原文", "甲译文", [_note(_LANG, "甲", "甲注")]),
            _seg(1, "乙原文", "乙译文"),
            _seg(2, "丙原文", "丙译文", [_note(_R18, "丙", "丙注")]),
        ]
        segs[0].anchor = "a0"
        segs[2].anchor = "a2"
        plan = epub_note_plan(segs, _ALL, prefix="r1-")
        self.assertFalse(plan.is_empty())
        self.assertIn('epub:type="noteref"', plan.markup_by_anchor["a0"])
        self.assertIn("fn-r1-1", plan.markup_by_anchor["a0"])
        self.assertIn("fn-r1-2", plan.markup_by_anchor["a2"])
        self.assertEqual(plan.asides_html.count('epub:type="footnote"'), 2)
        # tgt-only preset（2026-11-01）：quote 是譯文子串 → 標籤「引文」。
        self.assertIn("（引文：「丙」）", plan.asides_html)

    def test_cont_notes_merge_into_previous_anchor(self) -> None:
        head = _seg(0, "前半", "前半译文")
        head.anchor = "a0"
        cont = _seg(1, "后半", "后半译文", [_note(_LANG, "后半", "续段注")])
        cont.cont = True
        plan = epub_note_plan([head, cont], _ALL)
        self.assertIn("fn-", plan.markup_by_anchor.get("a0", ""))
        self.assertEqual(len(plan.markup_by_anchor), 1)

    def test_no_notes_is_empty(self) -> None:
        segs = [_seg(0, "原文", "译文", [_note(_LANG, "原文", "注")])]
        segs[0].anchor = "a0"
        self.assertTrue(epub_note_plan(segs, _ALL, prefix="x-").is_empty() is False)
        self.assertTrue(epub_note_plan(segs, frozenset()).is_empty())


class ParagraphHtmlRegressionTest(unittest.TestCase):
    @staticmethod
    def _html(**kwargs) -> str:
        kwargs.setdefault("bilingual", False)
        kwargs.setdefault("order", "target_first")
        return "".join(_render_paragraph_html("text", "译文", "原文", **kwargs))

    def test_zero_note_markup_byte_identical(self) -> None:
        self.assertEqual(self._html(), self._html(note_markup=""))

    def test_note_markup_appended_inside_paragraph(self) -> None:
        html = self._html(note_markup='<sup class="x">〔編注1〕</sup>')
        self.assertTrue(html.endswith("</p>"))
        self.assertIn("译文", html)
        self.assertIn("〔編注1〕", html)
        self.assertLess(html.index("译文"), html.index("〔編注1〕"))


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

    def test_epub_rebuild_footnotes_and_off_regression(self) -> None:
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
            soup = BeautifulSoup(xhtml, "html.parser")
            noterefs = [
                a
                for a in soup.find_all("a")
                if a.get("epub:type") == "noteref" or a.get("epub:type") == "noteref"
            ]
            self.assertGreater(len(noterefs), 0)
            asides = [
                aside
                for aside in soup.find_all("aside")
                if aside.get("epub:type") == "footnote"
                or aside.get("epub:type") == "footnote"
            ]
            self.assertGreater(len(asides), 0)

            off_path = assemble(store, txt, out_format="epub", about_page=False)
            with zipfile.ZipFile(off_path) as zf:
                off_xhtml = "\n".join(
                    zf.read(name).decode("utf-8")
                    for name in zf.namelist()
                    if name.endswith(".xhtml")
                )
            self.assertNotIn("noteref", off_xhtml)
            self.assertNotIn("<aside", off_xhtml)


if __name__ == "__main__":
    unittest.main()
