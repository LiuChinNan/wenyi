"""Ticket 03 — speech fix CLI 人工複核命令。

- `speech fix <input> --chapter N` 列該章 dialog 段（seg id + 原文頭 + AI 歸屬 + conf + status）
- stdin 選號定 speaker；`--idx <ch>/<seg>` 單錨直標
- 寫回 `chapters/ch{n}.json`，`meta={speaker, conf, status=confirmed}`，provenance=human
- `confirmed` 不被 AI 預填覆蓋；重跑冪等
- 章不存在 / seg 越界 → Exit 2
"""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

from typer.testing import CliRunner

from trans_novel.cli import app
from trans_novel.config import Config
from trans_novel.ingest.models import Chapter, Segment
from trans_novel.pipeline.runstore import RunStore


def _make_speech_store(d: str, book: str = "book") -> RunStore:
    """建立含 dialog 段 meta.speaker 的 RunStore 供測試。"""
    store = RunStore(os.path.join(d, "state", book))
    store.ensure_dirs()
    # 建立 manifest
    store._write_json(
        store.manifest_path,
        {
            "source_lang": "ja",
            "target_lang": "zh-TW",
            "chapters": [{"index": 0, "status": "done"}],
        },
    )
    # 建立章 0，含 3 個 dialog 段（meta 含 speaker/conf/status）
    ch = Chapter(
        index=0,
        title="第1章",
        segments=[
            Segment(index=0, source="与野は教室で本を読んでいた。"),
            Segment(
                index=1,
                source="「アタシ、これ面白いね」",
                meta={"speaker": "与野", "conf": 0.92, "status": "auto"},
            ),
            Segment(
                index=2,
                source="「秀一、これって結構疲れるんだねえ」",
                meta={"speaker": "波多江", "conf": 0.78, "status": "auto"},
            ),
            Segment(index=3, source="二人は笑った。"),
            # 無 speaker 的 unresolved 段（AI 判不出，供人工審）——
            # 確認後不得捏造 speaker（confirmed 假說話人會污染下游注入）
            Segment(
                index=4,
                source="「……そうかもね」",
                meta={"status": "unresolved"},
            ),
        ],
    )
    store.save_chapter(ch)
    return store


def _write_txt(d: str) -> str:
    """在臨時目錄寫入一個最小 .txt 作為 input 參數。"""
    path = os.path.join(d, "input.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("与野は教室で本を読んでいた。\n")
    return path


class TestSpeechFixCli(unittest.TestCase):
    """speech fix CLI 命令測試。"""

    def test_speech_fix_lists_dialog_segments(self):
        """--chapter 0 列出 dialog 段（seg id + 原文頭 + AI 歸屬 + conf + status）。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_speech_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app, ["speech", "fix", src, "--chapter", "0", "--no-grep"]
                )
            self.assertEqual(result.exit_code, 0, result.output)
            # 列出 dialog 段
            self.assertIn("与野", result.output)
            self.assertIn("波多江", result.output)

    def test_speech_fix_idx_anchor(self):
        """--idx 單錨直標：解析 ch/seg，校驗 seg 存在。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_speech_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app, ["speech", "fix", src, "--idx", "0/1", "--speaker", "与野"]
                )
            self.assertEqual(result.exit_code, 0, result.output)
            # 寫回 chapters/ch0.json
            ch = store.load_chapter(0)
            seg1 = ch.segments[1]
            self.assertEqual(seg1.meta.get("speaker"), "与野")
            self.assertEqual(seg1.meta.get("status"), "confirmed")

    def test_speech_fix_idx_seg_out_of_range(self):
        """--idx seg 越界 → Exit 2。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_speech_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app, ["speech", "fix", src, "--idx", "0/99", "--speaker", "与野"]
                )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("超出范围", result.output)

    def test_speech_fix_chapter_not_found(self):
        """章不存在 → Exit 2。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_speech_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(app, ["speech", "fix", src, "--chapter", "99"])
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("不存在", result.output)

    def test_speech_fix_confirmed_not_overwritten(self):
        """confirmed 段不被 AI 預填覆蓋；重跑冪等。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_speech_store(d)
            # 先手動確認 seg1
            ch = store.load_chapter(0)
            ch.segments[1].meta = {
                "speaker": "与野",
                "conf": 0.92,
                "status": "confirmed",
            }
            store.save_chapter(ch)

            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                # 重跑 --idx 0/1 同值覆寫（冪等）
                result = CliRunner().invoke(
                    app, ["speech", "fix", src, "--idx", "0/1", "--speaker", "与野"]
                )
                self.assertEqual(result.exit_code, 0, result.output)
                ch2 = store.load_chapter(0)
                self.assertEqual(ch2.segments[1].meta.get("status"), "confirmed")
                self.assertEqual(ch2.segments[1].meta.get("speaker"), "与野")

    def test_speech_fix_event_logged(self):
        """寫回後 events.jsonl 含 speech_fix 事件。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_speech_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app, ["speech", "fix", src, "--idx", "0/1", "--speaker", "与野"]
                )
                self.assertEqual(result.exit_code, 0, result.output)
            # 驗證事件（檔必須存在——log_event 會確保目錄與檔案）
            events_path = store.event_log_path
            self.assertTrue(os.path.isfile(events_path), "events.jsonl 應存在")
            with open(events_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
            event_found = any("speech_fix" in line for line in lines)
            self.assertTrue(event_found, "events.jsonl 應含 speech_fix 事件")

    def test_speech_fix_stdin_selection(self):
        """stdin 選號定 speaker：輸入選號後寫回 confirmed。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_speech_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                runner = CliRunner()
                result = runner.invoke(app, ["speech", "fix", src, "--chapter", "0"], input="1\n")
            self.assertEqual(result.exit_code, 0, result.output)
            ch = store.load_chapter(0)
            # seg1 被選中並寫回 confirmed；speaker/conf 原樣保留（不整包替換 meta）
            self.assertEqual(ch.segments[1].meta.get("status"), "confirmed")
            self.assertEqual(ch.segments[1].meta.get("speaker"), "与野")
            self.assertEqual(ch.segments[1].meta.get("conf"), 0.92)

    def test_speech_fix_stdin_speaker_correction(self):
        """stdin 選號後輸入新 speaker：更正 AI 預填誤判（speaker 覆寫 + conf=1.0）。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_speech_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                runner = CliRunner()
                # 選第 1 項（seg1，AI 預填 与野）→ 輸入新 speaker 柊木
                result = runner.invoke(
                    app, ["speech", "fix", src, "--chapter", "0"], input="1\n柊木\n"
                )
            self.assertEqual(result.exit_code, 0, result.output)
            ch = store.load_chapter(0)
            # AI 誤判被更正：speaker=柊木、conf=1.0、status=confirmed（複用 --idx 語義）
            self.assertEqual(ch.segments[1].meta.get("speaker"), "柊木")
            self.assertEqual(ch.segments[1].meta.get("conf"), 1.0)
            self.assertEqual(ch.segments[1].meta.get("status"), "confirmed")

    def test_speech_fix_speaker_requires_idx(self):
        """--speaker 不配 --idx → Exit 2（列表模式由 stdin 輸入，防靜默忽略）。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_speech_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app, ["speech", "fix", src, "--chapter", "0", "--speaker", "与野", "--no-grep"]
                )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("仅在 --idx 模式生效", result.output)

    def test_speech_fix_unresolved_keeps_no_speaker(self):
        """確認無 speaker 的 unresolved 段：不捏造 speaker，只升 status。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_speech_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                # 列表第 3 項 = seg4（unresolved 無 speaker）
                runner = CliRunner()
                result = runner.invoke(app, ["speech", "fix", src, "--chapter", "0"], input="3\n")
            self.assertEqual(result.exit_code, 0, result.output)
            ch = store.load_chapter(0)
            meta = ch.segments[4].meta
            self.assertEqual(meta.get("status"), "confirmed")
            self.assertNotIn("speaker", meta)  # 不捏造「未定」假說話人

    def test_speech_fix_idx_chapter_mutually_exclusive(self):
        """--idx 与 --chapter 同時提供 → Exit 2。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_speech_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app,
                    ["speech", "fix", src, "--idx", "0/1", "--chapter", "0", "--speaker", "与野"],
                )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("互斥", result.output)

    def test_speech_fix_no_dialog_segments(self):
        """無 dialog 段（無 meta.speaker）→ 提示無可審段。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = RunStore(os.path.join(d, "state", "book"))
            store.ensure_dirs()
            store._write_json(
                store.manifest_path,
                {
                    "source_lang": "ja",
                    "target_lang": "zh-TW",
                    "chapters": [{"index": 0, "status": "done"}],
                },
            )
            # 無 meta.speaker 的章
            ch = Chapter(
                index=0,
                title="第1章",
                segments=[
                    Segment(index=0, source="与野は教室で本を読んでいた。"),
                    Segment(index=1, source="二人は笑った。"),
                ],
            )
            store.save_chapter(ch)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(app, ["speech", "fix", src, "--chapter", "0"])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("無", result.output)


if __name__ == "__main__":
    unittest.main()
