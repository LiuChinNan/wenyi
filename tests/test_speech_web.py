"""本地说话人审校 Web UI（09-18-local-review-web-ui）测试。

覆盖：
- CLI `web`：store 缺失 / 静态资产缺失 / 绑定成功 / --no-browser
- `apply_speaker_batch`：confirm / assign / narration / 别名规范化 / stale / mixed 拒绝 / 事件形状
- GET 只读投影不写事件（no-op sink）
- HTTP handler：409 stale 响应
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from unittest.mock import patch

from typer.testing import CliRunner

from trans_novel.cli import app
from trans_novel.config import Config
from trans_novel.glossary.refiner import Refiner
from trans_novel.glossary.store import GlossaryStore, GlossaryTerm, review_term_verdict
from trans_novel.ingest.models import Chapter, Segment
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.runstore import RunStore
from trans_novel.speech_web import (
    apply_speaker_batch,
    build_book_payload,
    build_chapter_payload,
    build_glossary_payload,
    build_speaker_suggestions,
    start_speech_web,
)


def _make_speech_store(d: str, with_roster: bool = True) -> RunStore:
    """建立含 dialog 段 meta.speaker 的 RunStore（可选带角色 roster）。"""
    store = RunStore(os.path.join(d, "state", "book"))
    store.ensure_dirs()
    store._write_json(
        store.manifest_path,
        {
            "title": "测试之书",
            "source_lang": "ja",
            "target_lang": "zh-TW",
            "chapters": [{"index": 0, "title": "第1章", "status": "done"}],
        },
    )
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
            Segment(
                index=3,
                source="「……そうかもね」",
                meta={"status": "unresolved"},
            ),
        ],
    )
    store.save_chapter(ch)
    if with_roster:
        store.save_analysis(
            {
                "characters": [
                    {
                        "source": "与野",
                        "target": "与野",
                        "reading": "ヨノ",
                        "gender": "女",
                        "aliases": ["与野さん"],
                    },
                    {
                        "source": "波多江",
                        "target": "波多江",
                        "reading": "ハタエ",
                        "gender": "女",
                        "aliases": [],
                    },
                ],
            }
        )
    return store


def _write_txt(d: str) -> str:
    path = os.path.join(d, "input.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("与野は教室で本を読んでいた。\n")
    return path


def _cfg() -> Config:
    return Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})


class _StubServer:
    """供 CLI 测试用的最小 server 桩：serve_forever 立即返回，不阻塞。"""

    server_address = ("127.0.0.1", 0)

    def serve_forever(self) -> None:
        return None

    def server_close(self) -> None:
        return None


def _static_index_path() -> str:
    """CLI 从 __file__ 推导的静态资产路径（trans_novel/web_static/index.html）。"""
    import trans_novel.cli as cli_mod

    return os.path.join(os.path.dirname(os.path.abspath(cli_mod.__file__)), "web_static", "index.html")


@contextlib.contextmanager
def _with_static_asset():
    """临时创建 trans_novel/web_static/index.html 供 CLI 静态检查通过；退出时清理。"""
    path = _static_index_path()
    static_dir = os.path.dirname(path)
    created_dir = not os.path.isdir(static_dir)
    created_file = not os.path.isfile(path)
    os.makedirs(static_dir, exist_ok=True)
    if created_file:
        with open(path, "w", encoding="utf-8") as f:
            f.write("<html><body>stub</body></html>")
    try:
        yield
    finally:
        if created_file and os.path.isfile(path):
            os.remove(path)
        if created_dir and os.path.isdir(static_dir) and not os.listdir(static_dir):
            os.rmdir(static_dir)


@contextlib.contextmanager
def _without_static_asset():
    """临时隐藏 trans_novel/web_static/index.html（模拟未构建前端）；退出时恢复。"""
    path = _static_index_path()
    had_file = os.path.isfile(path)
    backup = path + ".bak"
    if had_file:
        os.replace(path, backup)
    try:
        yield
    finally:
        if had_file and os.path.isfile(backup):
            os.replace(backup, path)


class TestSpeechWebCli(unittest.TestCase):
    """`web` CLI 命令测试。"""

    def test_store_missing(self):
        """store 不存在 → Exit 1，提示先 prepare/translate。"""
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = RunStore(os.path.join(d, "state", "book"))
            store.ensure_dirs()
            with (
                patch("trans_novel.cli._load_config", return_value=_cfg()),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(app, ["web", src])
            self.assertEqual(result.exit_code, 1, result.output)
            self.assertIn("尚无进度", result.output)

    def test_static_missing(self):
        """静态资产缺失 → Exit 1，给出 pnpm 构建指引。"""
        with _without_static_asset():
            with tempfile.TemporaryDirectory() as d:
                src = _write_txt(d)
                store = _make_speech_store(d)
                with (
                    patch("trans_novel.cli._load_config", return_value=_cfg()),
                    patch("trans_novel.cli._runstore_for", return_value=store),
                    patch("trans_novel.speech_web.start_speech_web") as mock_start,
                ):
                    result = CliRunner().invoke(app, ["web", src])
                self.assertEqual(result.exit_code, 1, result.output)
                self.assertIn("pnpm", result.output)
                self.assertIn("build", result.output)
                mock_start.assert_not_called()

    def test_binds_and_serves(self):
        """成功监听：start_speech_web 以正确参数被调用。"""
        with _with_static_asset():
            with tempfile.TemporaryDirectory() as d:
                src = _write_txt(d)
                store = _make_speech_store(d)
                with (
                    patch("trans_novel.cli._load_config", return_value=_cfg()),
                    patch("trans_novel.cli._runstore_for", return_value=store),
                    patch("trans_novel.speech_web.start_speech_web") as mock_start,
                ):
                    mock_start.return_value = (_StubServer(), "http://127.0.0.1:0")
                    result = CliRunner().invoke(app, ["web", src])
                self.assertEqual(result.exit_code, 0, result.output)
                mock_start.assert_called_once()
                args, kwargs = mock_start.call_args
                # 第一参数是 store，第二是 static_dir
                self.assertIs(args[0], store)
                self.assertTrue(args[1].endswith("web_static"))
                self.assertEqual(kwargs.get("port"), 4569)
                self.assertEqual(kwargs.get("open_browser"), True)

    def test_no_browser_flag(self):
        """--no-browser → open_browser=False。"""
        with _with_static_asset():
            with tempfile.TemporaryDirectory() as d:
                src = _write_txt(d)
                store = _make_speech_store(d)
                with (
                    patch("trans_novel.cli._load_config", return_value=_cfg()),
                    patch("trans_novel.cli._runstore_for", return_value=store),
                    patch("trans_novel.speech_web.start_speech_web") as mock_start,
                ):
                    mock_start.return_value = (_StubServer(), "http://127.0.0.1:0")
                    result = CliRunner().invoke(app, ["web", src, "--no-browser"])
                self.assertEqual(result.exit_code, 0, result.output)
                kwargs = mock_start.call_args.kwargs
                self.assertEqual(kwargs.get("open_browser"), False)


class TestApplySpeakerBatch(unittest.TestCase):
    """apply_speaker_batch 各操作语义。"""

    def _store(self, d: str) -> RunStore:
        return _make_speech_store(d)

    def test_confirm(self):
        """confirm：现有非空说话人 → 规范化 source + status=confirmed。"""
        with tempfile.TemporaryDirectory() as d:
            store = self._store(d)
            payload = {
                "revision": build_chapter_payload(store, 0)["revision"],
                "operations": [{"segment_index": 1, "action": "confirm"}],
            }
            result = apply_speaker_batch(store, 0, payload)
            self.assertEqual(result["status"], "applied")
            ch = store.load_chapter(0)
            self.assertEqual(ch.segments[1].meta.get("speaker"), "与野")
            self.assertEqual(ch.segments[1].meta.get("status"), "confirmed")

    def test_assign(self):
        """assign：roster source → conf=1.0 + status=confirmed。"""
        with tempfile.TemporaryDirectory() as d:
            store = self._store(d)
            payload = {
                "revision": build_chapter_payload(store, 0)["revision"],
                "operations": [{"segment_index": 1, "action": "assign", "speaker": "波多江"}],
            }
            result = apply_speaker_batch(store, 0, payload)
            self.assertEqual(result["status"], "applied")
            ch = store.load_chapter(0)
            self.assertEqual(ch.segments[1].meta.get("speaker"), "波多江")
            self.assertEqual(ch.segments[1].meta.get("conf"), 1.0)
            self.assertEqual(ch.segments[1].meta.get("status"), "confirmed")

    def test_narration(self):
        """narration：删除 speaker/conf/status。"""
        with tempfile.TemporaryDirectory() as d:
            store = self._store(d)
            payload = {
                "revision": build_chapter_payload(store, 0)["revision"],
                "operations": [{"segment_index": 1, "action": "narration"}],
            }
            result = apply_speaker_batch(store, 0, payload)
            self.assertEqual(result["status"], "applied")
            ch = store.load_chapter(0)
            meta = ch.segments[1].meta
            self.assertNotIn("speaker", meta)
            self.assertNotIn("conf", meta)
            self.assertNotIn("status", meta)

    def test_alias_normalization(self):
        """confirm 把别名规范化为 canonical source。"""
        with tempfile.TemporaryDirectory() as d:
            store = self._store(d)
            # 段1 speaker 设为别名「与野さん」
            ch = store.load_chapter(0)
            ch.segments[1].meta = {"speaker": "与野さん", "conf": 0.92, "status": "auto"}
            store.save_chapter(ch)
            payload = {
                "revision": build_chapter_payload(store, 0)["revision"],
                "operations": [{"segment_index": 1, "action": "confirm"}],
            }
            result = apply_speaker_batch(store, 0, payload)
            self.assertEqual(result["status"], "applied")
            ch2 = store.load_chapter(0)
            # 别名「与野さん」→ canonical source「与野」
            self.assertEqual(ch2.segments[1].meta.get("speaker"), "与野")

    def test_stale_revision(self):
        """revision 不匹配 → 返回 stale，零章节写入。"""
        with tempfile.TemporaryDirectory() as d:
            store = self._store(d)
            payload = {
                "revision": "stale-rev",
                "operations": [{"segment_index": 1, "action": "confirm"}],
            }
            before = store.load_chapter(0).segments[1].meta.get("status")
            result = apply_speaker_batch(store, 0, payload)
            self.assertEqual(result["status"], "stale")
            after = store.load_chapter(0).segments[1].meta.get("status")
            self.assertEqual(before, after)  # 未写入

    def test_mixed_rejected(self):
        """mixed 段 → 首版拒绝操作。"""
        with tempfile.TemporaryDirectory() as d:
            store = self._store(d)
            ch = store.load_chapter(0)
            ch.segments[1].meta = {"speaker": "与野", "conf": 0.8, "status": "mixed"}
            store.save_chapter(ch)
            payload = {
                "revision": build_chapter_payload(store, 0)["revision"],
                "operations": [{"segment_index": 1, "action": "confirm"}],
            }
            with self.assertRaises(ValueError):
                apply_speaker_batch(store, 0, payload)

    def test_state_free_confirm_rejected(self):
        """无 attribution state 段（meta 无 speaker/conf/status）→ confirm 拒绝，零写入零事件。"""
        with tempfile.TemporaryDirectory() as d:
            store = self._store(d)
            # 段 0 无 meta（state-free）
            ch = store.load_chapter(0)
            self.assertFalse(
                "speaker" in (ch.segments[0].meta or {})
                or "conf" in (ch.segments[0].meta or {})
                or "status" in (ch.segments[0].meta or {}),
                "段 0 应为 state-free",
            )
            payload = {
                "revision": build_chapter_payload(store, 0)["revision"],
                "operations": [{"segment_index": 0, "action": "confirm"}],
            }
            with self.assertRaises(ValueError) as ctx:
                apply_speaker_batch(store, 0, payload)
            self.assertIn("attribution state", str(ctx.exception))
            # 零写入：段 0 meta 不变
            ch2 = store.load_chapter(0)
            self.assertEqual(ch2.segments[0].meta, {})
            # 零事件
            if os.path.isfile(store.event_log_path):
                with open(store.event_log_path, "r", encoding="utf-8") as f:
                    lines = [json.loads(line) for line in f if line.strip()]
                self.assertFalse(
                    [e for e in lines if e.get("event") == "speech_fix"],
                    "state-free 段被拒绝时不应有 speech_fix 事件",
                )

    def test_state_free_assign_rejected(self):
        """无 attribution state 段 → assign 拒绝。"""
        with tempfile.TemporaryDirectory() as d:
            store = self._store(d)
            payload = {
                "revision": build_chapter_payload(store, 0)["revision"],
                "operations": [{"segment_index": 0, "action": "assign", "speaker": "波多江"}],
            }
            with self.assertRaises(ValueError) as ctx:
                apply_speaker_batch(store, 0, payload)
            self.assertIn("attribution state", str(ctx.exception))

    def test_state_free_narration_rejected(self):
        """无 attribution state 段 → narration 拒绝。"""
        with tempfile.TemporaryDirectory() as d:
            store = self._store(d)
            payload = {
                "revision": build_chapter_payload(store, 0)["revision"],
                "operations": [{"segment_index": 0, "action": "narration"}],
            }
            with self.assertRaises(ValueError) as ctx:
                apply_speaker_batch(store, 0, payload)
            self.assertIn("attribution state", str(ctx.exception))

    def test_event_shape(self):
        """写回后 events.jsonl 含 speech_fix 事件（channel=web, provenance=human）。"""
        with tempfile.TemporaryDirectory() as d:
            store = self._store(d)
            payload = {
                "revision": build_chapter_payload(store, 0)["revision"],
                "operations": [{"segment_index": 1, "action": "assign", "speaker": "波多江"}],
            }
            apply_speaker_batch(store, 0, payload)
            events_path = store.event_log_path
            self.assertTrue(os.path.isfile(events_path))
            with open(events_path, "r", encoding="utf-8") as f:
                lines = [json.loads(line) for line in f if line.strip()]
            events = [e for e in lines if e.get("event") == "speech_fix"]
            self.assertTrue(events, "events.jsonl 应含 speech_fix 事件")
            ev = events[-1]
            self.assertEqual(ev.get("channel"), "web")
            self.assertEqual(ev.get("provenance"), "human")
            self.assertEqual(ev.get("action"), "assign")
            self.assertEqual(ev.get("chapter"), 0)
            self.assertEqual(ev.get("segment"), 1)

    def test_assign_misc(self):
        """assign MISC：虚拟杂角 speaker 成功写入（09-26-misc-speaker-dropdown）。"""
        with tempfile.TemporaryDirectory() as d:
            store = self._store(d)
            payload = {
                "revision": build_chapter_payload(store, 0)["revision"],
                "operations": [{"segment_index": 1, "action": "assign", "speaker": "MISC"}],
            }
            result = apply_speaker_batch(store, 0, payload)
            self.assertEqual(result["status"], "applied")
            ch = store.load_chapter(0)
            self.assertEqual(ch.segments[1].meta.get("speaker"), "MISC")
            self.assertEqual(ch.segments[1].meta.get("conf"), 1.0)
            self.assertEqual(ch.segments[1].meta.get("status"), "confirmed")

    def test_confirm_misc(self):
        """confirm MISC：已有 speaker=MISC 的段可重确认（_resolve_canonical 放行）。"""
        with tempfile.TemporaryDirectory() as d:
            store = self._store(d)
            ch = store.load_chapter(0)
            ch.segments[1].meta = {"speaker": "MISC", "conf": 1.0, "status": "confirmed"}
            store.save_chapter(ch)
            payload = {
                "revision": build_chapter_payload(store, 0)["revision"],
                "operations": [{"segment_index": 1, "action": "confirm"}],
            }
            result = apply_speaker_batch(store, 0, payload)
            self.assertEqual(result["status"], "applied")
            ch2 = store.load_chapter(0)
            self.assertEqual(ch2.segments[1].meta.get("speaker"), "MISC")
            self.assertEqual(ch2.segments[1].meta.get("status"), "confirmed")

    def test_assign_misc_empty_roster(self):
        """空 roster 下 MISC 仍可 assign（虚拟选项不依赖 roster）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_speech_store(d, with_roster=False)
            payload = {
                "revision": build_chapter_payload(store, 0)["revision"],
                "operations": [{"segment_index": 1, "action": "assign", "speaker": "MISC"}],
            }
            result = apply_speaker_batch(store, 0, payload)
            self.assertEqual(result["status"], "applied")
            ch = store.load_chapter(0)
            self.assertEqual(ch.segments[1].meta.get("speaker"), "MISC")


class TestGetProjection(unittest.TestCase):
    """GET 只读投影不写事件。"""

    def test_get_no_events(self):
        """build_chapter_payload 不追加 events.jsonl（no-op sink）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_speech_store(d)
            # 记录当前事件数
            def count_events():
                p = store.event_log_path
                if not os.path.isfile(p):
                    return 0
                with open(p, "r", encoding="utf-8") as f:
                    return sum(1 for _ in f if _.strip())
            before = count_events()
            payload = build_chapter_payload(store, 0)
            after = count_events()
            self.assertEqual(before, after, "GET 投影不应追加事件")
            # 校验 payload 形状
            self.assertEqual(payload["chapter"]["index"], 0)
            self.assertEqual(len(payload["chapter"]["segments"]), 4)
            self.assertEqual(payload["roster"][0]["source"], "与野")
            self.assertIn("revision", payload)
            self.assertEqual(payload["review_counts"]["auto"], 2)

    def test_book_payload(self):
        """build_book_payload 返回书名 + 章节摘要。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_speech_store(d)
            payload = build_book_payload(store)
            self.assertEqual(payload["title"], "测试之书")
            self.assertEqual(payload["chapters"][0]["index"], 0)
            self.assertEqual(payload["chapters"][0]["title"], "第1章")

    def test_book_payload_unconfirmed_count(self):
        """unconfirmed_count 只计 auto+unresolved，不计 confirmed/mixed。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_speech_store(d)
            # 在既有 fixture（seg 0 state-free, seg 1 auto, seg 2 auto, seg 3 unresolved）
            # 基础上追加 confirmed 和 mixed 段，验证计数只取 auto+unresolved。
            ch = store.load_chapter(0)
            ch.segments.append(
                Segment(index=4, source="「確認済み」", meta={"speaker": "与野", "conf": 1.0, "status": "confirmed"})
            )
            ch.segments.append(
                Segment(index=5, source="「混在」", meta={"speaker": "波多江", "conf": 0.5, "status": "mixed"})
            )
            store.save_chapter(ch)
            payload = build_book_payload(store)
            ch0 = payload["chapters"][0]
            # auto: seg 1, 2; unresolved: seg 3 → 3
            # confirmed: seg 4; mixed: seg 5 → 不计入
            self.assertEqual(ch0["unconfirmed_count"], 3)
            # 保留既有字段
            self.assertEqual(ch0["index"], 0)
            self.assertEqual(ch0["title"], "第1章")
            self.assertEqual(ch0["status"], "done")
            self.assertEqual(payload["title"], "测试之书")


class TestVoiceRulesDump(unittest.TestCase):
    """speaker-suggestions 构建时覆写全书 voice_rules.json（view-only derived cache）。"""

    def _make_dump_store(self, d: str):
        """含确认直引的单章 store：与野 ×2 差異化「はあ…そうだろ」。"""
        store = _make_speech_store(d)
        ch = store.load_chapter(0)
        ch.segments.extend(
            [
                Segment(
                    index=4,
                    source="「はあ、そうだろ」",
                    meta={"speaker": "与野", "conf": 0.9, "status": "confirmed"},
                ),
                Segment(
                    index=5,
                    source="「はあ本当にそうだろ」",
                    meta={"speaker": "与野", "conf": 0.9, "status": "confirmed"},
                ),
                Segment(index=6, source="「はあ、そうだろ」"),
            ]
        )
        store.save_chapter(ch)
        return store

    def test_dump_shape_no_anchors(self):
        """dump 为嵌套 {"speakers": {...}, "__punct__": {...}}；无 anchors。"""
        with tempfile.TemporaryDirectory() as d:
            store = self._make_dump_store(d)
            build_speaker_suggestions(store, 0)
            path = os.path.join(store.run_dir, "voice_rules.json")
            self.assertTrue(os.path.isfile(path), "构建时应覆写 voice_rules.json")
            with open(path, "r", encoding="utf-8") as f:
                raw = f.read()
            dump = json.loads(raw)
            # R7 嵌套形状
            self.assertIn("speakers", dump)
            self.assertIn("__punct__", dump)
            self.assertIn("与野", dump["speakers"])
            self.assertEqual(dump["speakers"]["与野"], sorted(dump["speakers"]["与野"]))
            self.assertTrue(all(isinstance(p, str) for p in dump["speakers"]["与野"]))
            self.assertNotIn("anchors", raw, "dump 不得含 anchor 索引")
            self.assertNotRegex(raw, r"ch\d+:")
            # 有序 pair 以句內順序近似呈現（R3：[^$PUCT_TERM」』]*?，$ 佔位不展開）
            self.assertTrue(any("[^$PUCT_TERM」』]*?" in p for p in dump["speakers"]["与野"]))
            # __punct__ 定義段存在且含三鍵
            self.assertIn("PUCT_TERM", dump["__punct__"])
            self.assertIn("SPAN_TAIL", dump["__punct__"])
            self.assertIn("STRONG_TERM", dump["__punct__"])

    def test_dump_punct_roundtrip(self):
        """$ 佔位經 _expand_punct 展開後語義與舊展開式等價（roundtrip 斷言）。"""
        from trans_novel.agents.voice_classifier import (
            _CUE_PATTERNS,
            _DUMP_COLLAPSE,
            _expand_punct,
        )

        # choke point 完整性：_CUE_PATTERNS 已全展開，不得殘留佔位
        for text, pat in _CUE_PATTERNS.items():
            self.assertNotIn("$", pat, f"cue {text} pattern 殘留未展開佔位：{pat}")
        with tempfile.TemporaryDirectory() as d:
            store = self._make_dump_store(d)
            build_speaker_suggestions(store, 0)
            path = os.path.join(store.run_dir, "voice_rules.json")
            with open(path, "r", encoding="utf-8") as f:
                dump = json.loads(f.read())
            punct = dump["__punct__"]
            # __punct__ 定義段與模組常數一致（同檔自含義）
            self.assertEqual(punct["PUCT_TERM"], _expand_punct("$PUCT_TERM"))
            self.assertEqual(punct["SPAN_TAIL"], _expand_punct("$SPAN_TAIL"))
            self.assertEqual(punct["STRONG_TERM"], _expand_punct("$STRONG_TERM"))
            for speaker, patterns in dump["speakers"].items():
                for p in patterns:
                    expanded = _expand_punct(p)
                    re.compile(expanded)  # 展開後必須是合法正則
                    # pair 收斂類：展開形 == _DUMP_COLLAPSE（單一來源錨點）
                    if "$PUCT_TERM" in p:
                        self.assertIn(_DUMP_COLLAPSE, expanded)
                    # 佔位形不得殘留在展開結果中
                    self.assertNotIn("$", expanded)

    def test_dump_overwrite_deterministic(self):
        """重复构建覆写且 bytes 一致（确定性）；章节 JSON 与 events 不变。"""
        with tempfile.TemporaryDirectory() as d:
            store = self._make_dump_store(d)
            ch_path = store.chapter_path(0)
            with open(ch_path, "r", encoding="utf-8") as f:
                ch_before = f.read()
            build_speaker_suggestions(store, 0)
            path = os.path.join(store.run_dir, "voice_rules.json")
            with open(path, "rb") as f:
                first = f.read()
            build_speaker_suggestions(store, 0)
            with open(path, "rb") as f:
                second = f.read()
            self.assertEqual(first, second, "同输入重复构建应 bytes 一致")
            with open(ch_path, "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), ch_before, "构建不得改章节 JSON")


    def test_dump_excludes_misc(self):
        """MISC 確認段不進 voice_rules.json dump（09-26-misc-speaker-dropdown）。"""
        from trans_novel.agents.voice_classifier import MISC_SPEAKER
        with tempfile.TemporaryDirectory() as d:
            store = _make_speech_store(d)
            ch = store.load_chapter(0)
            ch.segments.extend([
                Segment(
                    index=4,
                    source="「はあ、そうだろ」",
                    meta={"speaker": MISC_SPEAKER, "conf": 1.0, "status": "confirmed"},
                ),
                Segment(
                    index=5,
                    source="「はあ本当にそうだろ」",
                    meta={"speaker": MISC_SPEAKER, "conf": 1.0, "status": "confirmed"},
                ),
            ])
            store.save_chapter(ch)
            build_speaker_suggestions(store, 0)
            path = os.path.join(store.run_dir, "voice_rules.json")
            with open(path, "r", encoding="utf-8") as f:
                dump = json.loads(f.read())
            self.assertNotIn(MISC_SPEAKER, dump["speakers"], "MISC 不應出現在 dump")
            # suggestions 也不回傳 MISC speaker
            payload = build_speaker_suggestions(store, 0)
            for s in payload["suggestions"]:
                self.assertNotEqual(s.get("speaker"), MISC_SPEAKER)


class TestChapterPayloadExtensions(unittest.TestCase):
    """build_chapter_payload 新增 chapter_characters / chapter_style 直透。"""

    def test_chapter_with_analysis(self):
        """有分析章（ch10 形状）：chapter_characters 直透快照，chapter_style 直透 7 键。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_speech_store(d)
            ch = store.load_chapter(0)
            ch.meta["chapter_analysis"] = {
                "characters": [
                    {
                        "source": "波多江くん",
                        "target": "波多江",
                        "reading": "ハタエ",
                        "gender": "男",
                        "note": "本章欲求不满",
                        "pragmatics": {
                            "tenor": "平辈亲近",
                            "deixis": "自称「俺」，称与野为「与野さん」",
                            "stance": "直率",
                            "act": "低缓和",
                            "modality": "欲望高",
                            "register": "口语短句",
                            "target_voice": "自然口语",
                        },
                    },
                    {
                        "source": "与野",
                        "target": "与野",
                        "gender": "女",
                        "pragmatics": None,  # 旧角色 pragmatics=null 形状
                    },
                ],
                "tone": "冷",
                "narration": "第一人称",
                "pacing": "慢",
                "register": "口语",
                "dialogue_style": "吐槽",
                "rhetoric": "反讽",
                "style_note": "克制",
            }
            store.save_chapter(ch)
            payload = build_chapter_payload(store, 0)
            # chapter_characters 直透快照
            self.assertEqual(len(payload["chapter_characters"]), 2)
            self.assertEqual(payload["chapter_characters"][0]["source"], "波多江くん")
            self.assertEqual(
                payload["chapter_characters"][0]["pragmatics"]["deixis"],
                "自称「俺」，称与野为「与野さん」",
            )
            # 旧角色 pragmatics=null 直透（不崩）
            self.assertIsNone(payload["chapter_characters"][1]["pragmatics"])
            # chapter_style 7 键直透
            self.assertEqual(payload["chapter_style"]["tone"], "冷")
            self.assertEqual(payload["chapter_style"]["dialogue_style"], "吐槽")
            # revision 口径不变（roster 输入不变）
            self.assertIn("revision", payload)
            # GET 零写入
            before = _count_events(store)
            build_chapter_payload(store, 0)
            after = _count_events(store)
            self.assertEqual(before, after, "GET 投影不应追加事件")

    def test_chapter_without_analysis(self):
        """无分析章（ch0/ch1 形状）：chapter_characters=[] / chapter_style={}。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_speech_store(d)
            payload = build_chapter_payload(store, 0)
            self.assertEqual(payload["chapter_characters"], [])
            self.assertEqual(payload["chapter_style"], {})


class TestHttpHandler(unittest.TestCase):
    """HTTP handler：409 stale 响应。"""

    def test_409_stale(self):
        """POST 不匹配 revision → 409。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_speech_store(d)
            static_dir = os.path.join(d, "web_static")
            os.makedirs(static_dir, exist_ok=True)
            with open(os.path.join(static_dir, "index.html"), "w", encoding="utf-8") as f:
                f.write("<html><body>ok</body></html>")
            server, _ = start_speech_web(store, static_dir, port=0, open_browser=False)
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                host, port = "127.0.0.1", server.server_address[1]
                body = json.dumps(
                    {"revision": "wrong-rev", "operations": [{"segment_index": 1, "action": "confirm"}]}
                ).encode("utf-8")
                conn = HTTPConnection(host, port)
                conn.request(
                    "POST",
                    "/api/v1/chapters/0/speaker-batch",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 409)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["status"], "stale")
                self.assertIn("revision", data)
                conn.close()
            finally:
                server.shutdown()
                server.server_close()

    def test_200_applied(self):
        """POST 匹配 revision → 200 applied。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_speech_store(d)
            static_dir = os.path.join(d, "web_static")
            os.makedirs(static_dir, exist_ok=True)
            with open(os.path.join(static_dir, "index.html"), "w", encoding="utf-8") as f:
                f.write("<html><body>ok</body></html>")
            server, _ = start_speech_web(store, static_dir, port=0, open_browser=False)
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                host, port = "127.0.0.1", server.server_address[1]
                revision = build_chapter_payload(store, 0)["revision"]
                body = json.dumps(
                    {"revision": revision, "operations": [{"segment_index": 1, "action": "assign", "speaker": "波多江"}]}
                ).encode("utf-8")
                conn = HTTPConnection(host, port)
                conn.request(
                    "POST",
                    "/api/v1/chapters/0/speaker-batch",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["status"], "applied")
                self.assertEqual(data["applied"], 1)
                conn.close()
            finally:
                server.shutdown()
                server.server_close()

    def test_unknown_api_path_not_spa_fallback(self):
        """未知 /api/ 路径 → 404 JSON，不落入 SPA fallback（design.md 契约）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_speech_store(d)
            static_dir = os.path.join(d, "web_static")
            os.makedirs(static_dir, exist_ok=True)
            with open(os.path.join(static_dir, "index.html"), "w", encoding="utf-8") as f:
                f.write("<html><body>ok</body></html>")
            server, _ = start_speech_web(store, static_dir, port=0, open_browser=False)
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request("GET", "/api/v1/unknown")
                resp = conn.getresponse()
                self.assertEqual(resp.status, 404)
                self.assertEqual(
                    resp.getheader("Content-Type"), "application/json; charset=utf-8"
                )
                data = json.loads(resp.read().decode("utf-8"))
                self.assertIn("error", data)
                conn.close()
            finally:
                server.shutdown()
                server.server_close()

    def test_spa_fallback_serves_index(self):
        """非 API、非资产路径 → SPA fallback index.html。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_speech_store(d)
            static_dir = os.path.join(d, "web_static")
            os.makedirs(static_dir, exist_ok=True)
            with open(os.path.join(static_dir, "index.html"), "w", encoding="utf-8") as f:
                f.write("<html><body>spa</body></html>")
            server, _ = start_speech_web(store, static_dir, port=0, open_browser=False)
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request("GET", "/some/spa/route")
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                self.assertIn(b"spa", resp.read())
                conn.close()
            finally:
                server.shutdown()
                server.server_close()


def _make_glossary_store(d: str) -> RunStore:
    """建立含术语库的 RunStore（glossary.db 含 2 条术语：与野/です）。"""
    store = _make_speech_store(d)
    gstore = GlossaryStore(store.glossary_path)
    gstore.upsert_term(GlossaryTerm(source="与野", target="与野", type="person"), manual=True)
    gstore.upsert_term(GlossaryTerm(source="です", target="", type="term"), manual=True)
    return store


def _count_events(store: RunStore) -> int:
    """统计 events.jsonl 非空行数（GET 零副作用断言用）。"""
    p = store.event_log_path
    if not os.path.isfile(p):
        return 0
    with open(p, encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())


def _event_rows(store: RunStore) -> list[dict]:
    """读 events.jsonl 全部行为 dict 列表（web_error 行断言用）。"""
    p = store.event_log_path
    if not os.path.isfile(p):
        return []
    with open(p, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _start_server(d: str, store: RunStore):
    """起本地服务（127.0.0.1，端口 0，不开浏览器），返回 (server, static_dir)。"""
    static_dir = os.path.join(d, "web_static")
    os.makedirs(static_dir, exist_ok=True)
    with open(os.path.join(static_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write("<html><body>ok</body></html>")
    server, _ = start_speech_web(store, static_dir, port=0, open_browser=False)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server


class TestGlossaryEndpoints(unittest.TestCase):
    """glossary 只读端点：列表 + 命中位点 + GET 零副作用。"""

    def test_glossary_list_shape_and_verdict(self):
        """GET /api/v1/glossary 回术语列表：count + 逐词 verdict/reason/keep。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request("GET", "/api/v1/glossary")
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["count"], 2)
                self.assertEqual(len(data["terms"]), 2)
                self.assertFalse(data["grep_counts_available"])
                self.assertEqual(data["grep_counts"], {})
                by_source = {t["source"]: t for t in data["terms"]}
                # 逐词 verdict 必须与 review_term_verdict 一致
                gstore = GlossaryStore(store.glossary_path)
                pair = f"{store.load_manifest().get('source_lang', '')}->{store.load_manifest().get('target_lang', '')}"
                for term in gstore.all_terms():
                    verdict, reason = review_term_verdict(term, pair)
                    item = by_source[term.source]
                    self.assertEqual(item["verdict"], verdict)
                    self.assertEqual(item["reason"], reason)
                    self.assertIn("keep", item)
                conn.close()
            finally:
                server.shutdown()
                server.server_close()

    def test_glossary_list_projects_csv_grep_counts_for_live_sources_only(self):
        """CSV count 精确匹配 live source；缺 key 仍是 unknown，CSV-only key 不泄漏。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            path = os.path.join(store.run_dir, "glossary_candidates.csv")
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write("term,grep_count\n与野,17\n仅在CSV,99\n")

            data = build_glossary_payload(store)

            self.assertTrue(data["grep_counts_available"])
            self.assertEqual(data["grep_counts"], {"与野": 17})
            self.assertNotIn("です", data["grep_counts"])
            self.assertNotIn("仅在CSV", data["grep_counts"])

    def test_glossary_get_zero_events(self):
        """GET /api/v1/glossary 零副作用：请求前后 events.jsonl 行数不变。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            before = _count_events(store)
            try:
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request("GET", "/api/v1/glossary")
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                resp.read()
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            after = _count_events(store)
            self.assertEqual(after, before)

    def test_glossary_occurrences(self):
        """GET /api/v1/glossary/{term}/occurrences 回 grep 命中位点（ch:seg:occ 冒号契约）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request("GET", "/api/v1/glossary/%E4%B8%8E%E9%87%8E/occurrences")
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["term"], "与野")
                self.assertGreater(data["count"], 0)
                for occ in data["occurrences"]:
                    self.assertRegex(occ["index"], r"^\d+:\d+:\d+$")
                    self.assertEqual(occ["surface"], "与野")
                    self.assertIn("snippet", occ)
                conn.close()
            finally:
                server.shutdown()
                server.server_close()

    def test_unknown_glossary_api_404(self):
        """未知 /api/v1/glossary/*（非 /occurrences）→ 404 JSON，不落入 SPA。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request("GET", "/api/v1/glossary/%E4%B8%8E%E9%87%8E")
                resp = conn.getresponse()
                self.assertEqual(resp.status, 404)
                self.assertEqual(resp.getheader("Content-Type"), "application/json; charset=utf-8")
                data = json.loads(resp.read().decode("utf-8"))
                self.assertIn("error", data)
                conn.close()
            finally:
                server.shutdown()
                server.server_close()


class TestGlossaryWriteEndpoints(unittest.TestCase):
    """glossary 写入端点：fix 落库+keep、非法行原子拒绝、no_db claim、409 stale、事件字段。"""

    def _start(self, d: str, store: RunStore):
        return _start_server(d, store)

    def _get_revision(self, store: RunStore, server) -> str:
        """起服务后经 GET /api/v1/glossary 取 glossary_revision。"""
        conn = HTTPConnection("127.0.0.1", server.server_address[1])
        conn.request("GET", "/api/v1/glossary")
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        conn.close()
        return data["glossary_revision"]

    def test_fix_lands_in_db_and_keep(self):
        """POST /api/v1/glossary/fix 成功 → 术语落库且 keep=1。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                revision = self._get_revision(store, server)
                body = json.dumps(
                    {
                        "term": "です",
                        "target": "",
                        "type": "TERM",
                        "revision": revision,
                    }
                ).encode("utf-8")
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request(
                    "POST",
                    "/api/v1/glossary/fix",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["status"], "applied")
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            # 验证落库 + keep=0（R2：保存不設 keep）
            gstore = GlossaryStore(store.glossary_path)
            term = gstore.get_term("です")
            self.assertIsNotNone(term)
            self.assertFalse(term.keep)

    def _post_fix(self, server, payload: dict) -> tuple[int, dict]:
        conn = HTTPConnection("127.0.0.1", server.server_address[1])
        conn.request(
            "POST",
            "/api/v1/glossary/fix",
            body=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        conn.close()
        return resp.status, data

    def _post_retire(self, server, payload: dict) -> tuple[int, dict]:
        conn = HTTPConnection("127.0.0.1", server.server_address[1])
        conn.request(
            "POST",
            "/api/v1/glossary/retire",
            body=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        conn.close()
        return resp.status, data

    def test_retire_applied_and_revision_bumps(self):
        """POST /api/v1/glossary/retire 成功 → status='retired' 且 revision 推进。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                revision = self._get_revision(store, server)
                status, data = self._post_retire(server, {"term": "です", "revision": revision})
                self.assertEqual(status, 200)
                self.assertEqual(data["status"], "applied")
                self.assertNotEqual(data["revision"], revision)
            finally:
                server.shutdown()
                server.server_close()
            term = GlossaryStore(store.glossary_path).get_term("です")
            self.assertIsNotNone(term)
            self.assertEqual(term.status, "retired")

    def test_retire_stale_409_zero_write(self):
        """POST /api/v1/glossary/retire revision 不符 → 409，零写入。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                status, _ = self._post_retire(server, {"term": "です", "revision": "stale-rev"})
                self.assertEqual(status, 409)
            finally:
                server.shutdown()
                server.server_close()
            term = GlossaryStore(store.glossary_path).get_term("です")
            self.assertNotEqual(term.status, "retired")

    def test_retire_unknown_term_404(self):
        """POST /api/v1/glossary/retire 未知术语 → 404。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                revision = self._get_revision(store, server)
                status, _ = self._post_retire(server, {"term": "不存在", "revision": revision})
                self.assertEqual(status, 404)
            finally:
                server.shutdown()
                server.server_close()

    def test_fix_canonical_promotes_alias(self):
        """alias term 經 canonical=true 提升為 master；plain fix 允許直接編輯 alias 行字段。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                status, _ = self._post_fix(
                    server,
                    {"term": "羽根田ゼミ", "target": "羽根田研討會", "type": "TERM",
                     "canonical": True, "revision": self._get_revision(store, server)},
                )
                self.assertEqual(status, 200)
                status, _ = self._post_fix(
                    server,
                    {"term": "ゼミ", "target": "研討課", "type": "TERM",
                     "alias_to": "羽根田ゼミ", "revision": self._get_revision(store, server)},
                )
                self.assertEqual(status, 200)
                # plain fix（無 canonical/alias_to）允許直接編輯 alias 行字段（200 成功）
                status, data = self._post_fix(
                    server,
                    {"term": "ゼミ", "target": "研討課改", "type": "TERM",
                     "revision": self._get_revision(store, server)},
                )
                self.assertEqual(status, 200)
                self.assertEqual(data["status"], "applied")
                # canonical=true 提升成功（Web 新增能力）
                status, data = self._post_fix(
                    server,
                    {"term": "ゼミ", "target": "研討課", "type": "TERM",
                     "canonical": True, "revision": self._get_revision(store, server)},
                )
                self.assertEqual(status, 200)
                self.assertEqual(data["status"], "applied")
            finally:
                server.shutdown()
                server.server_close()

    def test_fix_canonical_alias_to_mutually_exclusive(self):
        """canonical 與 alias_to 並存 → 400，零寫入。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                status, _ = self._post_fix(
                    server,
                    {"term": "ゼミ", "target": "研討課", "type": "TERM",
                     "canonical": True, "alias_to": "羽根田ゼミ",
                     "revision": self._get_revision(store, server)},
                )
                self.assertEqual(status, 400)
            finally:
                server.shutdown()
                server.server_close()
            gstore = GlossaryStore(store.glossary_path)
            self.assertIsNone(gstore.get_term("ゼミ"))

    def test_nlp_fix_apply_invalid_row_atomic_reject(self):
        """POST /api/v1/glossary/nlp-fix-apply 非法行 → pre-validate 400 零写入（F2）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                revision = self._get_revision(store, server)
                # 非法行：source 含控制字符 → validate_pack_row 拒收 → 400 零写入
                rows = [
                    {
                        "term": "あ\x01い",
                        "target": "译法",
                        "type": "TERM",
                        "no_db": "",
                    }
                ]
                body = json.dumps({"rows": rows, "revision": revision}).encode("utf-8")
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request(
                    "POST",
                    "/api/v1/glossary/nlp-fix-apply",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 400)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertIn("invalid_row", data["error"])
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            # 非法行不落库（零写入）
            gstore = GlossaryStore(store.glossary_path)
            self.assertIsNone(gstore.get_term("あ\x01い"))

    def test_nlp_fix_apply_no_db_claim(self):
        """POST /api/v1/glossary/nlp-fix-apply no_db=1 行 → no_db_claims 计数，不建库。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                revision = self._get_revision(store, server)
                rows = [
                    {
                        "term": "新词",
                        "target": "新译",
                        "type": "TERM",
                        "no_db": "1",
                    }
                ]
                body = json.dumps({"rows": rows, "revision": revision}).encode("utf-8")
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request(
                    "POST",
                    "/api/v1/glossary/nlp-fix-apply",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["no_db_claims"], 1)
                self.assertEqual(data["upserted"], 0)
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            # no_db 行不建库
            gstore = GlossaryStore(store.glossary_path)
            self.assertIsNone(gstore.get_term("新词"))

    def test_nlp_fix_apply_keep_preserved(self):
        """F1：已 keep=1 的术语经 nlp-fix-apply 应用后 keep 保持为 1（不被重置为 0）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            # 先把「与野」标记为 keep=1
            gstore0 = GlossaryStore(store.glossary_path)
            gstore0.set_keep("与野", True)
            server = _start_server(d, store)
            try:
                revision = self._get_revision(store, server)
                # 行携带当前 keep（前端 F1 修复：NlpFixRow 含 keep）
                rows = [
                    {
                        "term": "与野",
                        "target": "与野",
                        "type": "PERSON",
                        "no_db": "",
                        "keep": True,
                    }
                ]
                body = json.dumps({"rows": rows, "revision": revision}).encode("utf-8")
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request(
                    "POST",
                    "/api/v1/glossary/nlp-fix-apply",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["upserted"], 1)
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            # keep 保持为 1（未被重置）
            gstore = GlossaryStore(store.glossary_path)
            term = gstore.get_term("与野")
            self.assertIsNotNone(term)
            self.assertTrue(term.keep)

    def test_nlp_fix_apply_prevalidate_400_zero_write(self):
        """F2：pre-validate 400 零写入（db-snapshot 断言 DB 未变 + 零事件）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            # DB 快照：记录所有术语的 (source, target, type, keep)
            gstore0 = GlossaryStore(store.glossary_path)
            def _snapshot(gs):
                return {
                    t.source: (t.target, t.type, bool(t.keep)) for t in gs.all_terms()
                }
            before = _snapshot(gstore0)
            events_before = _count_events(store)
            server = _start_server(d, store)
            try:
                revision = self._get_revision(store, server)
                # 非法行：source 含控制字符 → pre-validate 400
                rows = [
                    {
                        "term": "あ\x01い",
                        "target": "译法",
                        "type": "TERM",
                        "no_db": "",
                    }
                ]
                body = json.dumps({"rows": rows, "revision": revision}).encode("utf-8")
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request(
                    "POST",
                    "/api/v1/glossary/nlp-fix-apply",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 400)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertIn("invalid_row", data["error"])
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            # 零写入：DB 快照不变 + 零事件
            gstore = GlossaryStore(store.glossary_path)
            self.assertEqual(_snapshot(gstore), before)
            self.assertEqual(_count_events(store), events_before)

    def test_nlp_fix_apply_type_sync_db_ner(self):
        """F1：应用 type 变更后，DB type 与 NER type 一致（manual validate+upsert 路径）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                revision = self._get_revision(store, server)
                # 把「与野」的 type 从 person 改为 PERSON（白名单）
                rows = [
                    {
                        "term": "与野",
                        "target": "与野",
                        "type": "PERSON",
                        "no_db": "",
                    }
                ]
                body = json.dumps({"rows": rows, "revision": revision}).encode("utf-8")
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request(
                    "POST",
                    "/api/v1/glossary/nlp-fix-apply",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["upserted"], 1)
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            # DB type 已更新为 PERSON（manual 覆写），NER 腿用同一 validated term → DB type == NER type
            gstore = GlossaryStore(store.glossary_path)
            term = gstore.get_term("与野")
            self.assertIsNotNone(term)
            self.assertEqual(term.type, "PERSON")

    def test_fix_stale_409_zero_write(self):
        """POST /api/v1/glossary/fix revision 不符 → 409，零写入。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                body = json.dumps(
                    {"term": "です", "target": "", "type": "TERM", "revision": "stale-rev"}
                ).encode("utf-8")
                conn.request(
                    "POST",
                    "/api/v1/glossary/fix",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 409)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["status"], "stale")
                self.assertIn("revision", data)
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            # 零写入：です 的 keep 保持原值（_make_glossary_store 未 set_keep）
            gstore = GlossaryStore(store.glossary_path)
            term = gstore.get_term("です")
            self.assertIsNotNone(term)
            self.assertFalse(term.keep)

    def test_fix_event_fields(self):
        """POST /api/v1/glossary/fix 成功 → events.jsonl 事件含 provenance=human, channel=web。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                revision = self._get_revision(store, server)
                body = json.dumps(
                    {"term": "です", "target": "", "type": "TERM", "revision": revision}
                ).encode("utf-8")
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request(
                    "POST",
                    "/api/v1/glossary/fix",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                resp.read()
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            # 验证事件字段
            with open(store.event_log_path, encoding="utf-8") as f:
                events = [json.loads(line) for line in f if line.strip()]
            last = events[-1]
            self.assertEqual(last.get("event"), "glossary_fix")
            self.assertEqual(last.get("provenance"), "human")
            self.assertEqual(last.get("channel"), "web")
            self.assertEqual(last.get("term"), "です")

    def test_resolve_marks_term_ok_and_conflicts_resolved(self):
        """POST resolve → target/status/keep 生效，未决冲突清除，revision 前进。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            gstore = GlossaryStore(store.glossary_path)
            gstore.upsert_term(GlossaryTerm(source="与野", target="與野", type="PERSON"))
            self.assertEqual(gstore.get_term("与野").status, "conflict")
            server = _start_server(d, store)
            try:
                revision = self._get_revision(store, server)
                body = json.dumps(
                    {"term": "与野", "target": "与野同学", "revision": revision}
                ).encode("utf-8")
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request(
                    "POST",
                    "/api/v1/glossary/resolve",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["status"], "applied")
                self.assertEqual(data["term"], "与野")
                self.assertNotEqual(data["revision"], revision)
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            resolved = GlossaryStore(store.glossary_path).get_term("与野")
            self.assertEqual(resolved.target, "与野同学")
            self.assertEqual(resolved.status, "ok")
            self.assertFalse(resolved.keep)  # R2：裁決不設 keep
            conflicts = GlossaryStore(store.glossary_path).term_conflicts("与野")
            self.assertTrue(conflicts)
            self.assertTrue(all(row["resolved"] for row in conflicts))
            with open(store.event_log_path, encoding="utf-8") as f:
                event = json.loads(list(f)[-1])
            self.assertEqual(event["event"], "glossary_resolve")
            self.assertEqual(event["channel"], "web")
            self.assertEqual(event["provenance"], "human")

    def test_resolve_stale_409_zero_write(self):
        """POST resolve revision 不符 → 409，术语、冲突与事件均不写。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            gstore = GlossaryStore(store.glossary_path)
            gstore.upsert_term(GlossaryTerm(source="与野", target="與野", type="PERSON"))
            before = _db_snapshot(store)
            events_before = _count_events(store)
            server = _start_server(d, store)
            try:
                body = json.dumps(
                    {"term": "与野", "target": "与野同学", "revision": "stale-rev"}
                ).encode("utf-8")
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request(
                    "POST",
                    "/api/v1/glossary/resolve",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 409)
                self.assertEqual(json.loads(resp.read().decode("utf-8"))["status"], "stale")
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            self.assertEqual(_db_snapshot(store), before)
            self.assertEqual(_count_events(store), events_before)
            self.assertEqual(GlossaryStore(store.glossary_path).get_term("与野").status, "conflict")
            conflicts = GlossaryStore(store.glossary_path).term_conflicts("与野")
            self.assertTrue(all(not row["resolved"] for row in conflicts))

    def test_resolve_unknown_term_404(self):
        """POST resolve 未知术语 → 404。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                revision = self._get_revision(store, server)
                body = json.dumps(
                    {"term": "不存在", "target": "译法", "revision": revision}
                ).encode("utf-8")
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request("POST", "/api/v1/glossary/resolve", body=body)
                self.assertEqual(conn.getresponse().status, 404)
                conn.close()
            finally:
                server.shutdown()
                server.server_close()

    def test_resolve_empty_or_illegal_target_400(self):
        """POST resolve 空 target 或违反语言对规则 → 400。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                revision = self._get_revision(store, server)
                for target in ("", "ヨノ"):
                    body = json.dumps(
                        {"term": "与野", "target": target, "revision": revision}
                    ).encode("utf-8")
                    conn = HTTPConnection("127.0.0.1", server.server_address[1])
                    conn.request("POST", "/api/v1/glossary/resolve", body=body)
                    self.assertEqual(conn.getresponse().status, 400)
                    conn.close()
            finally:
                server.shutdown()
                server.server_close()


class TestGlossaryResolveGuards(unittest.TestCase):
    """B1：Web resolve 端點過渡守衛（retired→400、無未決衝突→400、零寫入）。"""

    def _post_resolve(self, server, term: str, target: str, revision: str) -> tuple[int, dict]:
        """POST /api/v1/glossary/resolve 輔助。"""
        body = json.dumps({"term": term, "target": target, "revision": revision}).encode("utf-8")
        conn = HTTPConnection("127.0.0.1", server.server_address[1])
        conn.request(
            "POST",
            "/api/v1/glossary/resolve",
            body=body,
            headers={"Content-Type": "application/json"},
        )
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        conn.close()
        return resp.status, data

    def _get_revision(self, server) -> str:
        """GET /api/v1/glossary 取 glossary_revision。"""
        conn = HTTPConnection("127.0.0.1", server.server_address[1])
        conn.request("GET", "/api/v1/glossary")
        data = json.loads(conn.getresponse().read().decode("utf-8"))
        conn.close()
        return data["glossary_revision"]

    def _add_open_conflict(self, gstore: GlossaryStore, source: str, proposed: str) -> None:
        """向 term_conflicts 插入一條未決衝突（resolved=0）。"""
        import time

        gstore.conn.execute(
            "INSERT INTO term_conflicts (source, existing_target, proposed_target, chapter, note, resolved, created_at) "
            "VALUES (?, ?, ?, 0, 'test', 0, ?)",
            (source, "既存", proposed, time.time()),
        )
        gstore.conn.commit()

    def test_resolve_retired_term_400(self):
        """POST resolve 已退役術語 → 400，零寫入（status 仍 retired、DB 快照與事件數不變）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            gstore = GlossaryStore(store.glossary_path)
            gstore.retire_term("です")
            before = _db_snapshot(store)
            events_before = _count_events(store)
            server = _start_server(d, store)
            try:
                revision = self._get_revision(server)
                status, _ = self._post_resolve(server, "です", "推薦譯法", revision)
                self.assertEqual(status, 400)
            finally:
                server.shutdown()
                server.server_close()
            self.assertEqual(_db_snapshot(store), before)
            self.assertEqual(_count_events(store), events_before)
            self.assertEqual(GlossaryStore(store.glossary_path).get_term("です").status, "retired")

    def test_resolve_no_open_conflicts_400(self):
        """POST resolve 無未決衝突（open_conflict_count==0）→ 400，零寫入。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            # です 在 _make_glossary_store 中為首次插入（target=""），無 term_conflicts 行 → open_conflict_count==0
            before = _db_snapshot(store)
            events_before = _count_events(store)
            server = _start_server(d, store)
            try:
                revision = self._get_revision(server)
                status, _ = self._post_resolve(server, "です", "推薦譯法", revision)
                self.assertEqual(status, 400)
            finally:
                server.shutdown()
                server.server_close()
            self.assertEqual(_db_snapshot(store), before)
            self.assertEqual(_count_events(store), events_before)

    def test_resolve_success_with_open_conflict(self):
        """POST resolve 有未決衝突 → 200，target/status 生效、衝突清除、revision 前進。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            gstore = GlossaryStore(store.glossary_path)
            self._add_open_conflict(gstore, "与野", "別譯法")
            server = _start_server(d, store)
            try:
                revision = self._get_revision(server)
                status, data = self._post_resolve(server, "与野", "与野同学", revision)
                self.assertEqual(status, 200)
                self.assertEqual(data["status"], "applied")
                self.assertNotEqual(data["revision"], revision)
            finally:
                server.shutdown()
                server.server_close()
            resolved = GlossaryStore(store.glossary_path).get_term("与野")
            self.assertEqual(resolved.target, "与野同学")
            self.assertEqual(resolved.status, "ok")
            self.assertFalse(resolved.keep)  # R2：裁決不設 keep
            conflicts = GlossaryStore(store.glossary_path).term_conflicts("与野")
            self.assertTrue(all(row["resolved"] for row in conflicts))


def _refine_fake_handler(messages, tier, json_mode):
    """fake LLM：从 user 消息提取待研究术语，回合法 refine JSON。"""
    import re

    user = messages[-1]["content"]
    match = re.search(r"【待研究術語】\s*\n\s*(\S+)", user)
    source = match.group(1) if match else "unknown"
    return json.dumps(
        {
            "source": source,
            "target": "推荐译法",
            "reading": "ヨノ",
            "aliases": ["与野さん"],
            "note": "冷静主角",
            "rationale": "高熵推荐",
        },
        ensure_ascii=False,
    )


def _start_server_with_refiner(d: str, store: RunStore):
    """起本地服务并注入 Refiner（fake LLM 通路），返回 (server, refiner)。"""
    from trans_novel.speech_web import start_speech_web

    client = FakeClient(handler=_refine_fake_handler)
    refiner = Refiner(client, _cfg())
    static_dir = os.path.join(d, "web_static")
    os.makedirs(static_dir, exist_ok=True)
    with open(os.path.join(static_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write("<html><body>ok</body></html>")
    server, _ = start_speech_web(
        store, static_dir, port=0, open_browser=False, refiner=refiner
    )
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, refiner


def _db_snapshot(store: RunStore) -> str:
    """glossary.db 全表快照（research 零写库断言用）。"""
    gstore = GlossaryStore(store.glossary_path)
    rows = gstore.conn.execute(
        "SELECT source,target,reading,type,gender,aliases,note FROM glossary ORDER BY source"
    ).fetchall()
    return json.dumps([dict(r) for r in rows], ensure_ascii=False, sort_keys=True)


class TestGlossaryRefineEndpoints(unittest.TestCase):
    """glossary refine 两步（research 零写库 / apply confirm 落库）+ conflicts 只读。"""

    def test_research_zero_write(self):
        """POST refine/research 回 proposal，请求前后 glossary.db 快照不变（零写库）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server, _ = _start_server_with_refiner(d, store)
            before = _db_snapshot(store)
            try:
                body = json.dumps({"term": "です"}).encode("utf-8")
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request(
                    "POST",
                    "/api/v1/glossary/refine/research",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["status"], "proposed")
                self.assertEqual(data["term"], "です")
                proposal = data["proposal"]
                self.assertEqual(proposal["source"], "です")
                self.assertEqual(proposal["target"], "推荐译法")
                self.assertIn("reading", proposal)
                self.assertIn("type", proposal)
                self.assertIn("gender", proposal)
                self.assertIn("aliases", proposal)
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            after = _db_snapshot(store)
            self.assertEqual(after, before)

    def test_apply_without_confirm_rejected(self):
        """POST refine/apply 未 confirm（confirm 缺省/false）→ 400，零写库。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server, _ = _start_server_with_refiner(d, store)
            before = _db_snapshot(store)
            try:
                revision = self._get_glossary_revision(store, server)
                body = json.dumps(
                    {
                        "proposal": {
                            "source": "です",
                            "target": "推荐译法",
                            "reading": "ヨノ",
                            "aliases": ["です"],
                            "note": "冷静主角",
                        },
                        "confirm": False,
                        "revision": revision,
                    }
                ).encode("utf-8")
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request(
                    "POST",
                    "/api/v1/glossary/refine/apply",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 400)
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            after = _db_snapshot(store)
            self.assertEqual(after, before)

    def test_apply_with_confirm_lands_and_keep(self):
        """POST refine/apply confirm=true + 有效 revision → 200，术语落库且 keep=1。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            # AC3：既有 keep=1 的詞經研議寫入新衝突 → keep 清 0
            gstore0 = GlossaryStore(store.glossary_path)
            gstore0.set_keep("です", True)
            gstore0.close()
            server, _ = _start_server_with_refiner(d, store)
            try:
                revision = self._get_glossary_revision(store, server)
                body = json.dumps(
                    {
                        "proposal": {
                            "source": "です",
                            "target": "推荐译法",
                            "reading": "ヨノ",
                            "aliases": ["です"],
                            "note": "冷静主角",
                        },
                        "confirm": True,
                        "revision": revision,
                    }
                ).encode("utf-8")
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request(
                    "POST",
                    "/api/v1/glossary/refine/apply",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["status"], "applied")
                self.assertFalse(data["keep_set"])  # R3：conflict 時 keep_set=False
                # 既有 target 空 vs 新 target 非空 → upsert 走冲突机制（保留旧值、记冲突）
                self.assertEqual(data["upsert_result"], "conflict")
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            gstore = GlossaryStore(store.glossary_path)
            term = gstore.get_term("です")
            self.assertIsNotNone(term)
            # 冲突机制保留既有空 target；新 target 记入 term_conflicts 待裁决
            self.assertEqual(term.target, "")
            self.assertFalse(term.keep)  # R3：conflict 時清 keep=0
            conflicts = gstore.term_conflicts("です")
            self.assertEqual(len(conflicts), 1)
            self.assertEqual(conflicts[0]["proposed_target"], "推荐译法")

    def test_apply_unchanged_preserves_keep(self):
        """AC3：refine/apply 同譯（unchanged）不動 keep——keep=0 保持 0，keep=1 保持 1。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            gstore0 = GlossaryStore(store.glossary_path)
            gstore0.upsert_term(GlossaryTerm(source="与野", target="旧译法", note="x"), manual=True)
            gstore0.set_keep("与野", True)
            gstore0.upsert_term(GlossaryTerm(source="山田", target="旧译"), manual=True)
            gstore0.close()
            server, _ = _start_server_with_refiner(d, store)
            try:
                revision = self._get_glossary_revision(store, server)
                for term_src in ("与野", "山田"):
                    status, data = self._post_apply(
                        server,
                        {
                            "proposal": {"source": term_src, "target": "旧译法" if term_src == "与野" else "旧译"},
                            "confirm": True,
                            "revision": revision,
                        },
                    )
                    self.assertEqual(status, 200)
                    self.assertEqual(data["upsert_result"], "unchanged")
                    self.assertFalse(data["keep_set"])  # refine 永不設 keep
                    revision = data["revision"]
            finally:
                server.shutdown()
                server.server_close()
            gstore = GlossaryStore(store.glossary_path)
            # keep=1 同譯 refine → 仍 1（不動）；keep=0 同譯 refine → 仍 0（不隱式 confirm）
            self.assertTrue(gstore.get_term("与野").keep)
            self.assertFalse(gstore.get_term("山田").keep)

    def test_conflicts_read_shape(self):
        """GET /api/v1/glossary/{term}/conflicts 回该术语的 term_conflicts 行（只读）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            # seed 一条 conflict（です 的 target 变更触发）
            gstore = GlossaryStore(store.glossary_path)
            gstore.conn.execute(
                "INSERT INTO term_conflicts (source, existing_target, proposed_target, chapter, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                ("です", "旧译法", "新译法", 0, 12345.0),
            )
            gstore.conn.commit()
            server, _ = _start_server_with_refiner(d, store)
            try:
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request("GET", "/api/v1/glossary/%E3%81%A7%E3%81%99/conflicts")
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["term"], "です")
                self.assertEqual(data["count"], 1)
                conflict = data["conflicts"][0]
                self.assertEqual(conflict["existing_target"], "旧译法")
                self.assertEqual(conflict["proposed_target"], "新译法")
                self.assertFalse(conflict["resolved"])
                conn.close()
            finally:
                server.shutdown()
                server.server_close()

    def _get_glossary_revision(self, store: RunStore, server) -> str:
        """经 GET /api/v1/glossary 取 glossary_revision。"""
        conn = HTTPConnection("127.0.0.1", server.server_address[1])
        conn.request("GET", "/api/v1/glossary")
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        conn.close()
        return data["glossary_revision"]

    def _post_apply(self, server, body: dict) -> tuple[int, dict]:
        """POST refine/apply 并回 (status, json)。"""
        conn = HTTPConnection("127.0.0.1", server.server_address[1])
        conn.request(
            "POST",
            "/api/v1/glossary/refine/apply",
            body=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        conn.close()
        return resp.status, data

    def test_apply_note_truncated_to_64(self):
        """note>64 → 后端硬截断入库 + 响应 note_truncated:true（2026-09-27 prd AC 2）。

        用新词（无既有条目）走 inserted 分支，截断后的 note 才落库；
        conflict 分支不写 note（store upsert 语义，冲突只记 term_conflicts）。
        """
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server, _ = _start_server_with_refiner(d, store)
            try:
                revision = self._get_glossary_revision(store, server)
                status, data = self._post_apply(
                    server,
                    {
                        "proposal": {
                            "source": "新词",
                            "target": "新译法",
                            "note": "长" * 80,
                        },
                        "confirm": True,
                        "revision": revision,
                    },
                )
                self.assertEqual(status, 200)
                self.assertTrue(data["note_truncated"])
            finally:
                server.shutdown()
                server.server_close()
            gstore = GlossaryStore(store.glossary_path)
            term = gstore.get_term("新词")
            self.assertIsNotNone(term)
            assert term is not None
            self.assertEqual(term.note, "长" * 64)

    def test_apply_note_within_limit_not_flagged(self):
        """note≤64 → note_truncated:false 正常入库（inserted 分支）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server, _ = _start_server_with_refiner(d, store)
            try:
                revision = self._get_glossary_revision(store, server)
                status, data = self._post_apply(
                    server,
                    {
                        "proposal": {
                            "source": "新词",
                            "target": "新译法",
                            "note": "短注",
                        },
                        "confirm": True,
                        "revision": revision,
                    },
                )
                self.assertEqual(status, 200)
                self.assertFalse(data["note_truncated"])
            finally:
                server.shutdown()
                server.server_close()
            gstore = GlossaryStore(store.glossary_path)
            term = gstore.get_term("新词")
            self.assertIsNotNone(term)
            assert term is not None
            self.assertEqual(term.note, "短注")

    def test_apply_note_only_writes_note_without_target_change(self):
        """note_only=true + 既有条目 target 不同 → target 对齐既有值走 unchanged，旧译法不变（AC 1/4）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            gstore0 = GlossaryStore(store.glossary_path)
            gstore0.upsert_term(GlossaryTerm(source="与野", target="旧译法"), manual=True)
            gstore0.close()
            server, _ = _start_server_with_refiner(d, store)
            try:
                revision = self._get_glossary_revision(store, server)
                status, data = self._post_apply(
                    server,
                    {
                        "proposal": {
                            "source": "与野",
                            "target": "新译法提案",
                            "note": "仅写备注",
                            "aliases": ["与野ちゃん"],
                        },
                        "confirm": True,
                        "revision": revision,
                        "note_only": True,
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(data["upsert_result"], "unchanged")
            finally:
                server.shutdown()
                server.server_close()
            gstore = GlossaryStore(store.glossary_path)
            term = gstore.get_term("与野")
            self.assertIsNotNone(term)
            assert term is not None
            # 旧译法保留，note/aliases 落库
            self.assertEqual(term.target, "旧译法")
            self.assertEqual(term.note, "仅写备注")
            self.assertIn("与野ちゃん", term.aliases)

    def test_apply_invalid_target_returns_400_not_500(self):
        """target 含假名 → ValueError 包成 400 可读错误码，非 500（AC 5）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server, _ = _start_server_with_refiner(d, store)
            try:
                revision = self._get_glossary_revision(store, server)
                status, data = self._post_apply(
                    server,
                    {
                        "proposal": {
                            "source": "です",
                            "target": "マスコミ",
                            "note": "x",
                        },
                        "confirm": True,
                        "revision": revision,
                    },
                )
                self.assertEqual(status, 400)
                self.assertIn("invalid_term_target_rule", data["error"])
            finally:
                server.shutdown()
                server.server_close()
            gstore = GlossaryStore(store.glossary_path)
            # です 既有条目（target=''）未被写入新 target；旧值不变
            term = gstore.get_term("です")
            self.assertIsNotNone(term)
            assert term is not None
            self.assertEqual(term.target, "")

    def test_apply_speech_marker_source_returns_400(self):
        """refiner writer 命中代名词 stoplist（如 私）→ 400，非 500。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server, _ = _start_server_with_refiner(d, store)
            try:
                revision = self._get_glossary_revision(store, server)
                status, data = self._post_apply(
                    server,
                    {
                        "proposal": {
                            "source": "私",
                            "target": "我",
                            "note": "x",
                        },
                        "confirm": True,
                        "revision": revision,
                    },
                )
                self.assertEqual(status, 400)
                self.assertEqual(data["error"], "speech_marker")
            finally:
                server.shutdown()
                server.server_close()

    def test_apply_note_only_without_existing_keeps_proposal_target(self):
        """note_only=true 但库内无既有条目 → 保持提案 target 原语义（正常 insert）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server, _ = _start_server_with_refiner(d, store)
            try:
                revision = self._get_glossary_revision(store, server)
                status, data = self._post_apply(
                    server,
                    {
                        "proposal": {
                            "source": "新词",
                            "target": "新译法",
                            "note": "短注",
                        },
                        "confirm": True,
                        "revision": revision,
                        "note_only": True,
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(data["upsert_result"], "inserted")
            finally:
                server.shutdown()
                server.server_close()
            gstore = GlossaryStore(store.glossary_path)
            term = gstore.get_term("新词")
            self.assertIsNotNone(term)
            assert term is not None
            self.assertEqual(term.target, "新译法")

    def test_apply_stale_revision_409_zero_write(self):
        """revision 不符 → 409 stale、零写库（前端 stale 提交的兜底，零写入不变）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server, _ = _start_server_with_refiner(d, store)
            before = _db_snapshot(store)
            try:
                status, _ = self._post_apply(
                    server,
                    {
                        "proposal": {
                            "source": "です",
                            "target": "推荐译法",
                            "note": "x",
                        },
                        "confirm": True,
                        "revision": "bogus-revision",
                    },
                )
                self.assertEqual(status, 409)
            finally:
                server.shutdown()
                server.server_close()
            after = _db_snapshot(store)
            self.assertEqual(after, before)

    def test_apply_value_error_logs_web_error(self):
        """FOREIGN_LANG 既有条目 + 新旧 note 皆缺 `原語:` → 400 + web_error 行（09-28）。

        既有 FOREIGN_LANG（note 无 原語:）時 carry-over 无源可抽 → 硬闸照常拒收；
        响应带 code/log_event/log_ts，events.jsonl 可 grep web_error 行
        （endpoint/term/code/message 字段齐全），下次免复现直接查日志。
        """
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            gstore0 = GlossaryStore(store.glossary_path)
            # 直写种子（upsert_term 不经 validate_term_claim 收敛边界，FOREIGN_LANG 硬闸不拦）
            gstore0.upsert_term(
                GlossaryTerm(source="ハーレム", target="群交", type="FOREIGN_LANG", note="常見外來語"),
                manual=True,
            )
            gstore0.close()
            server, _ = _start_server_with_refiner(d, store)
            try:
                revision = self._get_glossary_revision(store, server)
                status, data = self._post_apply(
                    server,
                    {
                        "proposal": {
                            "source": "ハーレム",
                            "target": "群交",
                            "note": "常見外來語，無原語標記",
                        },
                        "confirm": True,
                        "revision": revision,
                    },
                )
                self.assertEqual(status, 400)
                self.assertEqual(data["error"], "missing_orig_spelling")
                self.assertEqual(data["code"], "missing_orig_spelling")
                self.assertEqual(data["log_event"], "web_error")
                self.assertTrue(data["log_ts"])
            finally:
                server.shutdown()
                server.server_close()
            rows = [r for r in _event_rows(store) if r.get("event") == "web_error"]
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual(row["endpoint"], "refine_apply")
            self.assertEqual(row["term"], "ハーレム")
            self.assertEqual(row["code"], "missing_orig_spelling")
            self.assertIn("missing_orig_spelling", row["message"])
            self.assertLessEqual(len(row["message"]), 200)

    def test_apply_stale_logs_web_error(self):
        """409 stale 也记 web_error 行（design：所有失败分支含 409）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server, _ = _start_server_with_refiner(d, store)
            try:
                status, data = self._post_apply(
                    server,
                    {
                        "proposal": {"source": "です", "target": "推荐译法", "note": "x"},
                        "confirm": True,
                        "revision": "bogus-revision",
                    },
                )
                self.assertEqual(status, 409)
                self.assertEqual(data["code"], "stale_revision")
                self.assertEqual(data["log_event"], "web_error")
                self.assertTrue(data["log_ts"])
            finally:
                server.shutdown()
                server.server_close()
            rows = [r for r in _event_rows(store) if r.get("event") == "web_error"]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["endpoint"], "refine_apply")
            self.assertEqual(rows[0]["term"], "です")
            self.assertEqual(rows[0]["code"], "stale_revision")

    def test_research_exception_500_logs_web_error(self):
        """research 未捕获异常 → 500 + web_error 行（此前裸奤断连接零日志）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server, refiner = _start_server_with_refiner(d, store)
            refiner.research = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("LLM 炸了"))
            try:
                body = json.dumps({"term": "です"}).encode("utf-8")
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request(
                    "POST",
                    "/api/v1/glossary/refine/research",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 500)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["code"], "llm_error")
                self.assertEqual(data["log_event"], "web_error")
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            rows = [r for r in _event_rows(store) if r.get("event") == "web_error"]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["endpoint"], "refine_research")
            self.assertEqual(rows[0]["term"], "です")
            self.assertEqual(rows[0]["code"], "llm_error")
            self.assertIn("LLM 炸了", rows[0]["message"])

    def test_research_value_error_400_logs_web_error(self):
        """research 抛 ValueError → 400（design §3.2：ValueError→400 / 其他→500）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server, refiner = _start_server_with_refiner(d, store)
            refiner.research = lambda *a, **k: (_ for _ in ()).throw(ValueError("bad_requestish"))
            try:
                body = json.dumps({"term": "です"}).encode("utf-8")
                conn = HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request(
                    "POST",
                    "/api/v1/glossary/refine/research",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 400)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["code"], "bad_requestish")
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
            rows = [r for r in _event_rows(store) if r.get("event") == "web_error"]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["endpoint"], "refine_research")


class TestHostBinding(unittest.TestCase):
    """--host 参数回归：默认 127.0.0.1，--host 0.0.0.0 对外。"""

    def test_default_binds_loopback(self):
        """默认 host 为 127.0.0.1：server.server_address[0] == '127.0.0.1'。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_speech_store(d)
            static_dir = os.path.join(d, "web_static")
            os.makedirs(static_dir, exist_ok=True)
            with open(os.path.join(static_dir, "index.html"), "w", encoding="utf-8") as f:
                f.write("<html><body>ok</body></html>")
            server, url = start_speech_web(store, static_dir, port=0, open_browser=False)
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                self.assertEqual(server.server_address[0], "127.0.0.1")
                self.assertTrue(url.startswith("http://127.0.0.1:"))
            finally:
                server.shutdown()
                server.server_close()

    def test_host_0_0_0_0(self):
        """host='0.0.0.0'：server.server_address[0] == '0.0.0.0'。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_speech_store(d)
            static_dir = os.path.join(d, "web_static")
            os.makedirs(static_dir, exist_ok=True)
            with open(os.path.join(static_dir, "index.html"), "w", encoding="utf-8") as f:
                f.write("<html><body>ok</body></html>")
            server, url = start_speech_web(
                store, static_dir, port=0, open_browser=False, host="0.0.0.0"
            )
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                self.assertEqual(server.server_address[0], "0.0.0.0")
                self.assertIn("<host>", url)
            finally:
                server.shutdown()
                server.server_close()

    def test_cli_host_passthrough(self):
        """CLI --host 0.0.0.0 透传到 start_speech_web。"""
        with _with_static_asset():
            with tempfile.TemporaryDirectory() as d:
                src = _write_txt(d)
                store = _make_speech_store(d)
                with (
                    patch("trans_novel.cli._load_config", return_value=_cfg()),
                    patch("trans_novel.cli._runstore_for", return_value=store),
                    patch("trans_novel.speech_web.start_speech_web") as mock_start,
                ):
                    mock_start.return_value = (_StubServer(), "http://<host>:0")
                    result = CliRunner().invoke(app, ["web", src, "--host", "0.0.0.0"])
                self.assertEqual(result.exit_code, 0, result.output)
                kwargs = mock_start.call_args.kwargs
                self.assertEqual(kwargs.get("host"), "0.0.0.0")
                self.assertEqual(kwargs.get("open_browser"), False)

    def test_cli_default_host(self):
        """CLI 无 --host 时默认 127.0.0.1。"""
        with _with_static_asset():
            with tempfile.TemporaryDirectory() as d:
                src = _write_txt(d)
                store = _make_speech_store(d)
                with (
                    patch("trans_novel.cli._load_config", return_value=_cfg()),
                    patch("trans_novel.cli._runstore_for", return_value=store),
                    patch("trans_novel.speech_web.start_speech_web") as mock_start,
                ):
                    mock_start.return_value = (_StubServer(), "http://127.0.0.1:0")
                    result = CliRunner().invoke(app, ["web", src])
                self.assertEqual(result.exit_code, 0, result.output)
                kwargs = mock_start.call_args.kwargs
                self.assertEqual(kwargs.get("host"), "127.0.0.1")
                self.assertEqual(kwargs.get("open_browser"), True)

    def test_cli_default_port(self):
        """CLI 无 --port 时默认 4569（硬编码复用，与 vite proxy 对齐）。"""
        with _with_static_asset():
            with tempfile.TemporaryDirectory() as d:
                src = _write_txt(d)
                store = _make_speech_store(d)
                with (
                    patch("trans_novel.cli._load_config", return_value=_cfg()),
                    patch("trans_novel.cli._runstore_for", return_value=store),
                    patch("trans_novel.speech_web.start_speech_web") as mock_start,
                ):
                    mock_start.return_value = (_StubServer(), "http://127.0.0.1:4569")
                    result = CliRunner().invoke(app, ["web", src])
                self.assertEqual(result.exit_code, 0, result.output)
                kwargs = mock_start.call_args.kwargs
                self.assertEqual(kwargs.get("port"), 4569)

    def test_cli_port_passthrough(self):
        """CLI --port 透传到 start_speech_web。"""
        with _with_static_asset():
            with tempfile.TemporaryDirectory() as d:
                src = _write_txt(d)
                store = _make_speech_store(d)
                with (
                    patch("trans_novel.cli._load_config", return_value=_cfg()),
                    patch("trans_novel.cli._runstore_for", return_value=store),
                    patch("trans_novel.speech_web.start_speech_web") as mock_start,
                ):
                    mock_start.return_value = (_StubServer(), "http://127.0.0.1:1234")
                    result = CliRunner().invoke(app, ["web", src, "--port", "1234"])
                self.assertEqual(result.exit_code, 0, result.output)
                kwargs = mock_start.call_args.kwargs
                self.assertEqual(kwargs.get("port"), 1234)

    def test_cli_port_occupied(self):
        """端口被占用（OSError）→ Exit 1 + 提示换 --port，不另找端口。"""
        with _with_static_asset():
            with tempfile.TemporaryDirectory() as d:
                src = _write_txt(d)
                store = _make_speech_store(d)
                with (
                    patch("trans_novel.cli._load_config", return_value=_cfg()),
                    patch("trans_novel.cli._runstore_for", return_value=store),
                    patch(
                        "trans_novel.speech_web.start_speech_web",
                        side_effect=OSError("address in use"),
                    ),
                ):
                    result = CliRunner().invoke(app, ["web", src])
                self.assertEqual(result.exit_code, 1, result.output)
                self.assertIn("--port", result.output)


class TestGlossaryConfirmUnconfirm(unittest.TestCase):
    """T2 後端：open_conflict_count 投影 + confirm/unconfirm 端點守衛。"""

    def _post(self, server, path: str, payload: dict) -> tuple[int, dict]:
        conn = HTTPConnection("127.0.0.1", server.server_address[1])
        conn.request(
            "POST",
            path,
            body=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        conn.close()
        return resp.status, data

    def _get(self, server, path: str) -> dict:
        conn = HTTPConnection("127.0.0.1", server.server_address[1])
        conn.request("GET", path)
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        conn.close()
        return data

    def _add_open_conflict(self, gstore: GlossaryStore, source: str, proposed: str) -> None:
        """向 term_conflicts 插入一條未決衝突（resolved=0）。"""
        import time
        gstore.conn.execute(
            "INSERT INTO term_conflicts (source, existing_target, proposed_target, chapter, note, resolved, created_at) "
            "VALUES (?, ?, ?, 0, 'test', 0, ?)",
            (source, "既存", proposed, time.time()),
        )
        gstore.conn.commit()

    def test_payload_includes_open_conflict_count(self):
        """GET /api/v1/glossary 每詞回傳 open_conflict_count（term_conflicts resolved=0 計數）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            gstore = GlossaryStore(store.glossary_path)
            self._add_open_conflict(gstore, "です", "別譯法")
            self._add_open_conflict(gstore, "です", "另一譯法")
            server = _start_server(d, store)
            try:
                data = self._get(server, "/api/v1/glossary")
                terms = {t["source"]: t for t in data["terms"]}
                self.assertEqual(terms["です"]["open_conflict_count"], 2)
                self.assertEqual(terms["与野"]["open_conflict_count"], 0)
            finally:
                server.shutdown()
                server.server_close()

    def test_confirm_success_sets_keep(self):
        """POST /api/v1/glossary/confirm 成功 → 200 + keep=1。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                revision = self._get(server, "/api/v1/glossary")["glossary_revision"]
                status, data = self._post(
                    server,
                    "/api/v1/glossary/confirm",
                    {"term": "です", "revision": revision},
                )
                self.assertEqual(status, 200)
                self.assertEqual(data["status"], "applied")
            finally:
                server.shutdown()
                server.server_close()
            gstore = GlossaryStore(store.glossary_path)
            term = gstore.get_term("です")
            self.assertTrue(term.keep)

    def test_confirm_unknown_term_404(self):
        """POST /api/v1/glossary/confirm 未知術語 → 404。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                revision = self._get(server, "/api/v1/glossary")["glossary_revision"]
                status, _ = self._post(
                    server,
                    "/api/v1/glossary/confirm",
                    {"term": "不存在", "revision": revision},
                )
                self.assertEqual(status, 404)
            finally:
                server.shutdown()
                server.server_close()

    def test_confirm_retired_term_400(self):
        """POST /api/v1/glossary/confirm 已退役術語 → 400。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            gstore = GlossaryStore(store.glossary_path)
            gstore.retire_term("です")
            server = _start_server(d, store)
            try:
                revision = self._get(server, "/api/v1/glossary")["glossary_revision"]
                status, _ = self._post(
                    server,
                    "/api/v1/glossary/confirm",
                    {"term": "です", "revision": revision},
                )
                self.assertEqual(status, 400)
            finally:
                server.shutdown()
                server.server_close()

    def test_confirm_open_conflicts_400(self):
        """POST /api/v1/glossary/confirm 有未決衝突 → 400 零寫入。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            gstore = GlossaryStore(store.glossary_path)
            self._add_open_conflict(gstore, "です", "別譯法")
            server = _start_server(d, store)
            try:
                revision = self._get(server, "/api/v1/glossary")["glossary_revision"]
                status, _ = self._post(
                    server,
                    "/api/v1/glossary/confirm",
                    {"term": "です", "revision": revision},
                )
                self.assertEqual(status, 400)
            finally:
                server.shutdown()
                server.server_close()
            term = GlossaryStore(store.glossary_path).get_term("です")
            self.assertFalse(term.keep)

    def test_confirm_stale_409(self):
        """POST /api/v1/glossary/confirm revision 不符 → 409 零寫入。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                status, _ = self._post(
                    server,
                    "/api/v1/glossary/confirm",
                    {"term": "です", "revision": "stale-rev"},
                )
                self.assertEqual(status, 409)
            finally:
                server.shutdown()
                server.server_close()
            term = GlossaryStore(store.glossary_path).get_term("です")
            self.assertFalse(term.keep)

    def test_unconfirm_success_sets_keep_false(self):
        """POST /api/v1/glossary/unconfirm 成功 → 200 + keep=0。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            gstore = GlossaryStore(store.glossary_path)
            gstore.set_keep("です", True)
            server = _start_server(d, store)
            try:
                revision = self._get(server, "/api/v1/glossary")["glossary_revision"]
                status, data = self._post(
                    server,
                    "/api/v1/glossary/unconfirm",
                    {"term": "です", "revision": revision},
                )
                self.assertEqual(status, 200)
                self.assertEqual(data["status"], "applied")
            finally:
                server.shutdown()
                server.server_close()
            term = GlossaryStore(store.glossary_path).get_term("です")
            self.assertFalse(term.keep)

    def test_unconfirm_unknown_term_404(self):
        """POST /api/v1/glossary/unconfirm 未知術語 → 404。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            server = _start_server(d, store)
            try:
                revision = self._get(server, "/api/v1/glossary")["glossary_revision"]
                status, _ = self._post(
                    server,
                    "/api/v1/glossary/unconfirm",
                    {"term": "不存在", "revision": revision},
                )
                self.assertEqual(status, 404)
            finally:
                server.shutdown()
                server.server_close()

    def test_unconfirm_open_conflicts_400(self):
        """POST /api/v1/glossary/unconfirm 有未決衝突 → 400 零寫入。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            gstore = GlossaryStore(store.glossary_path)
            gstore.set_keep("です", True)
            self._add_open_conflict(gstore, "です", "別譯法")
            server = _start_server(d, store)
            try:
                revision = self._get(server, "/api/v1/glossary")["glossary_revision"]
                status, _ = self._post(
                    server,
                    "/api/v1/glossary/unconfirm",
                    {"term": "です", "revision": revision},
                )
                self.assertEqual(status, 400)
            finally:
                server.shutdown()
                server.server_close()
            term = GlossaryStore(store.glossary_path).get_term("です")
            self.assertTrue(term.keep)

    def test_unconfirm_stale_409(self):
        """POST /api/v1/glossary/unconfirm revision 不符 → 409 零寫入。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_glossary_store(d)
            gstore = GlossaryStore(store.glossary_path)
            gstore.set_keep("です", True)
            server = _start_server(d, store)
            try:
                status, _ = self._post(
                    server,
                    "/api/v1/glossary/unconfirm",
                    {"term": "です", "revision": "stale-rev"},
                )
                self.assertEqual(status, 409)
            finally:
                server.shutdown()
                server.server_close()
            term = GlossaryStore(store.glossary_path).get_term("です")
            self.assertTrue(term.keep)


if __name__ == "__main__":
    unittest.main()
