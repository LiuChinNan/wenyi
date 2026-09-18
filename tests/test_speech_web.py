"""本地说话人审校 Web UI（09-18-local-review-web-ui）测试。

覆盖：
- CLI `speech web`：store 缺失 / 静态资产缺失 / 绑定成功 / --no-browser
- `apply_speaker_batch`：confirm / assign / narration / 别名规范化 / stale / mixed 拒绝 / 事件形状
- GET 只读投影不写事件（no-op sink）
- HTTP handler：409 stale 响应
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from unittest.mock import patch

from typer.testing import CliRunner

from trans_novel.cli import app
from trans_novel.config import Config
from trans_novel.ingest.models import Chapter, Segment
from trans_novel.pipeline.runstore import RunStore
from trans_novel.speech_web import (
    apply_speaker_batch,
    build_book_payload,
    build_chapter_payload,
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
    """`speech web` CLI 命令测试。"""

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
                result = CliRunner().invoke(app, ["speech", "web", src])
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
                    result = CliRunner().invoke(app, ["speech", "web", src])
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
                    result = CliRunner().invoke(app, ["speech", "web", src])
                self.assertEqual(result.exit_code, 0, result.output)
                mock_start.assert_called_once()
                args, kwargs = mock_start.call_args
                # 第一参数是 store，第二是 static_dir
                self.assertIs(args[0], store)
                self.assertTrue(args[1].endswith("web_static"))
                self.assertEqual(kwargs.get("port"), 0)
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
                    result = CliRunner().invoke(app, ["speech", "web", src, "--no-browser"])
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


if __name__ == "__main__":
    unittest.main()
