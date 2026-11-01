"""HTML 匯出的樣式注入與呼叫端 flag 回歸（離線，零 LLM）。

兩個已發生過的漂移面（2026-11-02）：
1. `html_writer` 與 EPUB 共用章節渲染器，泡泡/卡片會出現在 HTML 匯出，但樣式只注入
   雙語那一份 → 產生沒有框線、沒有首行縮排的裸 `<fieldset>`；
2. `strip_indent` / `narration` 是「呼叫端必須顯式傳」的設計，曾整組漏傳而無人發現。

這裡在**呼叫端層級**斷言：HTML 匯出注入泡泡樣式、EPUB 匯出注入排版基線並剝前導全角空格。
"""

from __future__ import annotations

import os
import tempfile
import unittest
import zipfile

from tests.sample_data import write_sample_txt
from trans_novel.assemble.html_writer import _assemble_html
from trans_novel.assemble.writer import assemble
from trans_novel.ingest.models import KIND_TEXT, Chapter, Segment
from trans_novel.ingest.segmenter import load_document
from trans_novel.pipeline.runstore import RunStore


class _FakeStore:
    """只實作 `_assemble_html` 需要的兩個讀取入口（免造一份真 state）。"""

    def __init__(self, chapter: Chapter) -> None:
        self._chapter = chapter
        self.manifest = {
            "fmt": "txt",
            "title": "樣本書",
            "target_lang": "zh",
            "meta": {},
            "chapters": [{"index": 0}],
        }

    def load_manifest(self) -> dict:
        return self.manifest

    def load_chapter(self, ci: int) -> Chapter:
        return self._chapter


def _chapter_with_quote_and_note() -> Chapter:
    template = (
        "<html><body>"
        '<p data-tn-id="p1">原文台詞</p>'
        '<p data-tn-id="p2">原文敘述</p>'
        "</body></html>"
    )
    segments = [
        Segment(index=0, source="原文台詞", kind=KIND_TEXT, target="「你好」", anchor="p1"),
        Segment(index=1, source="原文敘述", kind=KIND_TEXT, target="接著她笑了", anchor="p2"),
    ]
    return Chapter(index=0, title="樣本", segments=segments, template=template, href="ch1.xhtml")


class HtmlWriterRenderStylesTest(unittest.TestCase):
    def test_bubble_markup_gets_dialog_and_narration_styles(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.html")
            _assemble_html(_FakeStore(_chapter_with_quote_and_note()), "src.txt", path)
            with open(path, encoding="utf-8") as f:
                html = f.read()
        # 泡泡確實出現在 HTML 匯出（與 EPUB 共用渲染器）；此樣本無 speaker → 匿名泡泡
        self.assertIn('<fieldset class="tn-dlg', html)
        self.assertIn("tn-dlg--anon", html)
        # 樣式必須一起來，否則那是裸標記
        self.assertIn('id="tn-dialog-style"', html)
        self.assertIn('id="tn-narration-style"', html)

    def test_no_note_or_bubble_styles_when_not_used(self) -> None:
        chapter = _chapter_with_quote_and_note()
        chapter.segments[0].target = "译文一"  # 不再是台詞
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.html")
            _assemble_html(_FakeStore(chapter), "src.txt", path)
            with open(path, encoding="utf-8") as f:
                html = f.read()
        self.assertNotIn("<fieldset", html)
        self.assertNotIn('id="tn-dialog-style"', html)
        self.assertNotIn('id="tn-note-style"', html)
        # 排版基線與台詞無關（敘述段也要首行縮排）
        self.assertIn('id="tn-narration-style"', html)

    def test_html_export_also_strips_leading_ideographic_space(self) -> None:
        """HTML 匯出同樣注入 1em 基線 → 必須同樣剝前導　，否則疊成 2em。

        兩條分支（epub 來源走 `_render_epub_resources`、template 走 `_render_chapter_html`）
        的 flag 必須一致，這是實際發生過的漂移面。
        """
        chapter = _chapter_with_quote_and_note()
        chapter.segments[1].target = "　接著她笑了"
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.html")
            _assemble_html(_FakeStore(chapter), "src.txt", path)
            with open(path, encoding="utf-8") as f:
                html = f.read()
        self.assertIn("<p>接著她笑了</p>", html)
        self.assertNotIn("<p>　", html)


class EpubCallerFlagsTest(unittest.TestCase):
    """EPUB 匯出必須顯式帶 `strip_indent` / `narration`（兩者都曾漏傳）。"""

    def test_epub_strips_leading_ideographic_space(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = RunStore(os.path.join(d, "state"))
            manifest = store.stage_document(load_document(txt, "ja", "zh"))
            chapter = store.load_chapter(manifest["chapters"][0]["index"])
            # 植入一條前導全角空格的譯文（模擬 LLM 沿用原文縮排）
            for segment in chapter.segments:
                if not segment.source.strip():
                    continue
                segment.target = "　" + (segment.target or segment.source)
                break
            store.save_chapter(chapter)
            manifest["initialized"] = True
            store.save_manifest(manifest)
            out = assemble(store, txt, out_path=os.path.join(d, "o.epub"), out_format="epub")
            with zipfile.ZipFile(out) as zf:
                xhtml = "\n".join(
                    zf.read(name).decode("utf-8")
                    for name in zf.namelist()
                    if name.endswith(".xhtml")
                )
        self.assertNotIn("<p>　", xhtml)
        # `narration` flag：排版基線必須注入
        self.assertIn('id="tn-narration-style"', xhtml)


if __name__ == "__main__":
    unittest.main()
