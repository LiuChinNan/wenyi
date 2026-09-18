"""本地说话人审校 Web 服务（单书、localhost-only）。

包装现有 `speech fix` 工作流：仅绑定 ``127.0.0.1`` 的标准库 HTTP 服务，
同源提供已构建的前端静态资产与 JSON API。不引入框架、认证、CORS 或服务端草稿。

API 边界（见 design.md）：
- ``GET /api/v1/book`` — 固定书籍名称 + 章节摘要
- ``GET /api/v1/chapters/{chapter}`` — 全章 segments + 章节角色 roster + 审校计数 + revision
- ``POST /api/v1/chapters/{chapter}/speaker-batch`` — 校验并原子应用一组说话人操作

写入一律经 ``RunStore`` 契约（全书锁 + 原子章节保存 + JSONL 事件），
GET 只读投影注入无副作用 event sink，不写 state 或 events。
"""

from __future__ import annotations

import hashlib
import json
import os
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .agents.char_index import select_chapter_characters
from .pipeline.runstore import RunStore

__all__ = [
    "build_book_payload",
    "build_chapter_payload",
    "chapter_revision",
    "apply_speaker_batch",
    "SpeechWebHandler",
    "start_speech_web",
]

# GET 只读投影用的无副作用事件 sink：select_chapter_characters 的 fallback/
# passthrough 会调 log_event；注入 no-op 保证 GET 不追加 JSONL。
def _noop_event(*_args: Any, **_kwargs: Any) -> None:
    """无副作用事件 sink，供 GET 投影使用，避免章节读取追加 events。"""
    return None


def _roster_for_chapter(store: RunStore, ci: int) -> list[dict[str, Any]]:
    """取该章角色 roster（复用 select_chapter_characters，注入 no-op sink）。"""
    characters = (store.load_analysis() or {}).get("characters") or []
    chapter = store.load_chapter(ci)
    roster, _ = select_chapter_characters(_noop_event, ci, characters, chapter.text_segments)
    return roster


def _project_segment(seg: Any) -> dict[str, Any]:
    """投影单个 Segment 为 API 形状（保留 index/source/target/kind/meta）。"""
    return {
        "index": seg.index,
        "source": seg.source,
        "target": seg.target,
        "kind": seg.kind,
        "meta": dict(seg.meta or {}),
    }


def _review_counts(chapter: Any) -> dict[str, int]:
    """按段级 status 统计审校进度（auto/unresolved/confirmed/mixed）。"""
    counts = {"auto": 0, "unresolved": 0, "confirmed": 0, "mixed": 0}
    for seg in chapter.segments:
        meta = seg.meta or {}
        status = meta.get("status")
        if status in counts:
            counts[status] += 1
    return counts


def chapter_revision(chapter: Any, roster: list[dict[str, Any]]) -> str:
    """章节序列化内容 + 实际 roster 的规范 JSON hash（revision SSOT）。"""
    payload = [chapter.to_dict(), roster]
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.md5(encoded.encode("utf-8")).hexdigest()


def build_book_payload(store: RunStore) -> dict[str, Any]:
    """固定书籍的只读名称与章节摘要（含每章 unconfirmed_count）。"""
    manifest = store.load_manifest()
    chapters = []
    for c in manifest.get("chapters", []):
        ci = c.get("index")
        try:
            chapter = store.load_chapter(ci)
            unconfirmed = sum(
                1 for seg in chapter.segments
                if (seg.meta or {}).get("status") in ("auto", "unresolved")
            )
        except (OSError, KeyError, ValueError):
            unconfirmed = 0
        chapters.append({
            "index": ci,
            "title": c.get("title", ""),
            "status": c.get("status", ""),
            "unconfirmed_count": unconfirmed,
        })
    return {
        "title": manifest.get("title", ""),
        "source_lang": manifest.get("source_lang", ""),
        "target_lang": manifest.get("target_lang", ""),
        "chapters": chapters,
    }


def build_chapter_payload(store: RunStore, ci: int) -> dict[str, Any]:
    """按顺序的全部 segments、该章节 roster、review 计数、revision。"""
    chapter = store.load_chapter(ci)
    roster = _roster_for_chapter(store, ci)
    return {
        "chapter": {
            "index": chapter.index,
            "title": chapter.title,
            "segments": [_project_segment(seg) for seg in chapter.segments],
        },
        "roster": roster,
        "review_counts": _review_counts(chapter),
        "revision": chapter_revision(chapter, roster),
    }


def _resolve_canonical(speaker: str, roster: list[dict[str, Any]]) -> str:
    """把说话人名称规范化为 canonical source（精确 source 或唯一 alias）。"""
    for c in roster:
        if c.get("source") == speaker:
            return c["source"]
    matches = [c for c in roster if speaker in (c.get("aliases") or [])]
    if len(matches) == 1:
        return matches[0]["source"]
    if len(matches) > 1:
        raise ValueError(f"说话人「{speaker}」是歧义别名，无法唯一规范化")
    raise ValueError(f"说话人「{speaker}」不在本章角色 roster")


def _roster_sources(roster: list[dict[str, Any]]) -> set[str]:
    sources: set[str] = set()
    for c in roster:
        src = c.get("source")
        if isinstance(src, str):
            sources.add(src)
    return sources


def apply_speaker_batch(store: RunStore, ci: int, payload: dict[str, Any]) -> dict[str, Any]:
    """校验并原子应用一组说话人操作。

    请求体：``{"revision": "...", "operations": [{segment_index, action, speaker?}]}``。
    在全书锁内重读、全量校验、内存应用、一次 ``save_chapter``；
    任一操作非法 → 零章节写入、零事件；revision 不匹配 → 返回 stale（HTTP 409）。
    """
    operations = payload.get("operations")
    if not isinstance(operations, list):
        raise ValueError("operations 必须是列表")

    with store.lock():
        chapter = store.load_chapter(ci)
        roster = _roster_for_chapter(store, ci)
        expected = chapter_revision(chapter, roster)
        if payload.get("revision") != expected:
            return {"status": "stale", "revision": expected}

        sources = _roster_sources(roster)
        seg_by_index = {seg.index: seg for seg in chapter.segments}
        seen: set[int] = set()
        applied = 0

        # 全量校验 + 内存应用（任一无效即回滚，不落盘）
        for op in operations:
            if not isinstance(op, dict):
                raise ValueError("每个 operation 必须是对象")
            idx = op.get("segment_index")
            action = op.get("action")
            if not isinstance(idx, int) or isinstance(idx, bool):
                raise ValueError("segment_index 必须是整数")
            if idx in seen:
                raise ValueError(f"segment_index {idx} 在批次中重复")
            seen.add(idx)
            seg = seg_by_index.get(idx)
            if seg is None:
                raise ValueError(f"segment_index {idx} 超出章节范围")
            meta = seg.meta or {}
            if not ("speaker" in meta or "conf" in meta or "status" in meta):
                raise ValueError(f"segment {idx} 无 attribution state（只读旁白），不可操作")
            if meta.get("status") == "mixed":
                raise ValueError(f"segment {idx} 为 mixed 段，首版不可操作")

            if action == "confirm":
                current = (seg.meta or {}).get("speaker")
                if not isinstance(current, str) or not current.strip():
                    raise ValueError(f"segment {idx} confirm 需要非空预测说话人")
                seg.meta["speaker"] = _resolve_canonical(current.strip(), roster)
                seg.meta["status"] = "confirmed"
                applied += 1
            elif action == "assign":
                speaker = op.get("speaker")
                if not isinstance(speaker, str) or not speaker.strip():
                    raise ValueError(f"segment {idx} assign 需要 speaker")
                if speaker.strip() not in sources:
                    raise ValueError(f"segment {idx} assign 的 speaker 不在 roster")
                seg.meta["speaker"] = speaker.strip()
                seg.meta["conf"] = 1.0
                seg.meta["status"] = "confirmed"
                applied += 1
            elif action == "narration":
                seg.meta.pop("speaker", None)
                seg.meta.pop("conf", None)
                seg.meta.pop("status", None)
                applied += 1
            else:
                raise ValueError(f"segment {idx} 未知 action：{action}")

        # 全部通过 → 一次原子保存 + 逐操作事件
        store.save_chapter(chapter)
        for op in operations:
            idx = op.get("segment_index")
            action = op.get("action")
            seg = seg_by_index[idx]
            store.log_event(
                "speech_fix",
                chapter=ci,
                segment=idx,
                speaker=seg.meta.get("speaker"),
                action=action,
                channel="web",
                provenance="human",
            )
        return {"status": "applied", "applied": applied, "revision": chapter_revision(chapter, _roster_for_chapter(store, ci))}


class SpeechWebHandler(BaseHTTPRequestHandler):
    """同源服务已构建静态资产与 JSON API 的 HTTP handler。"""

    store: RunStore
    static_dir: str
    book_title: str

    def _json(self, code: int, data: Any) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _static_path(self, url_path: str) -> str | None:
        """解析静态路径并限制在 static_dir 根目录内（防路径穿越）。"""
        rel = url_path.split("?", 1)[0].lstrip("/")
        base = os.path.abspath(self.static_dir)
        target = os.path.abspath(os.path.join(base, rel or "index.html"))
        if target != base and not target.startswith(base + os.sep):
            return None
        if os.path.isfile(target):
            return target
        return None

    def _serve_static(self, url_path: str) -> None:
        """服务静态资产；非资产路径回退 index.html（SPA fallback）。"""
        path = self._static_path(url_path)
        if path is None:
            path = os.path.join(self.static_dir, "index.html")
            if not os.path.isfile(path):
                self._json(404, {"error": "static asset not found"})
                return
        with open(path, "rb") as f:
            data = f.read()
        ext = os.path.splitext(path)[1].lower()
        mime = {
            ".html": "text/html; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".svg": "image/svg+xml",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".ico": "image/x-icon",
            ".woff": "font/woff",
            ".woff2": "font/woff2",
        }.get(ext, "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/api/v1/book":
            self._json(200, build_book_payload(self.store))
            return
        if path.startswith("/api/v1/chapters/"):
            ci_raw = path.rsplit("/", 1)[-1]
            try:
                ci = int(ci_raw)
            except ValueError:
                self._json(400, {"error": f"非法章节索引：{ci_raw}"})
                return
            try:
                self._json(200, build_chapter_payload(self.store, ci))
            except (OSError, KeyError, ValueError) as exc:
                self._json(404, {"error": f"章节 {ci_raw} 不存在：{exc}"})
            return
        if path.startswith("/api/"):
            # API 路径不落入 SPA fallback（design.md 契约）
            self._json(404, {"error": "unknown API"})
            return
        # 非 API 路径 → 静态资产 / SPA fallback
        self._serve_static(path)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if not path.startswith("/api/v1/chapters/") or not path.endswith("/speaker-batch"):
            self._json(404, {"error": "unknown API"})
            return
        # /api/v1/chapters/{ci}/speaker-batch
        ci_raw = path[len("/api/v1/chapters/"):-len("/speaker-batch")]
        try:
            ci = int(ci_raw)
        except ValueError:
            self._json(400, {"error": f"非法章节索引：{ci_raw}"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._json(400, {"error": "Content-Length 非法"})
            return
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._json(400, {"error": "请求体不是合法 JSON"})
            return
        try:
            result = apply_speaker_batch(self.store, ci, payload)
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
            return
        if result.get("status") == "stale":
            self._json(409, result)
            return
        self._json(200, result)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        """静默默认访问日志，避免污染 CLI 控制台。"""
        return None


def start_speech_web(
    store: RunStore,
    static_dir: str,
    port: int = 0,
    open_browser: bool = True,
) -> tuple[ThreadingHTTPServer, str]:
    """启动仅绑定 127.0.0.1 的本地服务；成功监听后按开关打开浏览器。

    返回 ``(server, url)``；``url`` 为实际监听地址（端口 0 时取实际端口）。
    """
    handler = type(
        "_BoundSpeechWebHandler",
        (SpeechWebHandler,),
        {"store": store, "static_dir": static_dir},
    )
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    if open_browser:
        webbrowser.open_new_tab(url)
    return server, url
