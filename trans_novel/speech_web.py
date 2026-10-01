"""本地说话人审校 Web 服务（单书、默认 loopback）。

包装现有 `speech fix` 工作流：标准库 HTTP 服务，默认绑定 ``127.0.0.1``；
传 ``host="0.0.0.0"`` 可对外监听（LAN / Tailscale 可达）。
同源提供已构建的前端静态资产与 JSON API。不引入框架、认证、CORS 或服务端草稿。

API 边界（见 design.md）：
- ``GET /api/v1/book`` — 固定书籍名称 + 章节摘要
- ``GET /api/v1/chapters/{chapter}`` — 全章 segments + 章节角色 roster + 审校计数 + revision
- ``POST /api/v1/chapters/{chapter}/speaker-batch`` — 校验并原子应用一组说话人操作
- ``GET /api/v1/glossary?status=&search=`` — book-scoped 术语列表（all_terms + 逐词 verdict/reason/keep）
- ``GET /api/v1/glossary/{term}/occurrences?skip_reviewed=`` — 术语 grep 命中位点（ch:seg:occ 冒号契约）
- ``GET /api/v1/glossary/{term}/conflicts`` — 术语冲突只读投影（term_conflicts 行，裁决/合并写路径不在首版）
- ``POST /api/v1/glossary/fix`` — 单词 fix_all 语义（validate→upsert+canonical+NER；keep 由 confirm 端點管，R2 解耦）
- ``POST /api/v1/glossary/nlp-fix-apply`` — import_pack 同书回放（5 计数）
- ``POST /api/v1/glossary/refine/research`` — LLM 深度研究术语，回 proposal（零写库）
- ``POST /api/v1/glossary/refine/apply`` — 人工 confirm 后 upsert 落库（conflict 時清 keep；不設 keep）

写入一律经 ``RunStore`` 契约（全书锁 + 原子章节保存 + JSONL 事件），
GET 投影注入无副作用 event sink，不写章节 JSON 或 events；唯一的 GET 写入是
``voice_rules.json`` inspection 视图原子覆写（view-only derived cache）。
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .agents.char_index import select_chapter_characters
from .agents.voice_classifier import (
    MISC_SPEAKER,
    build_ordered_pair_rules,
    build_voice_rules,
    rules_to_regex_dump,
    suggest_speakers,
)
from .pipeline.runstore import RunStore, write_json_atomic

# 全書 classifier inspection 視圖檔名（view-only derived cache；matcher 不讀回）。
_VOICE_RULES_FILENAME = "voice_rules.json"

__all__ = [
    "MISC_SPEAKER",
    "build_book_payload",
    "build_chapter_payload",
    "build_speaker_suggestions",
    "build_glossary_payload",
    "build_glossary_occurrences",
    "build_glossary_conflicts",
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


def _chapter_analysis(chapter: Any) -> dict[str, Any]:
    """取 ``chapter.meta['chapter_analysis']``（缺块/非 dict 回空 dict）。"""
    ca = (chapter.meta or {}).get("chapter_analysis")
    return ca if isinstance(ca, dict) else {}


def _chapter_characters(chapter: Any) -> list[dict[str, Any]]:
    """该章角色快照（``chapter_analysis.characters`` 直透，缺块/非 list 回 ``[]``）。"""
    chars = _chapter_analysis(chapter).get("characters")
    return chars if isinstance(chars, list) else []


# 章风格 7 键（design.md：tone/narration/pacing/register/dialogue_style/rhetoric/style_note）。
_CHAPTER_STYLE_KEYS = ("tone", "narration", "pacing", "register", "dialogue_style", "rhetoric", "style_note")


def _chapter_style(chapter: Any) -> dict[str, Any]:
    """章风格 7 键直透（缺键不补，缺整块回 ``{}``）。"""
    ca = _chapter_analysis(chapter)
    return {k: ca[k] for k in _CHAPTER_STYLE_KEYS if k in ca}


def build_chapter_payload(store: RunStore, ci: int) -> dict[str, Any]:
    """按顺序的全部 segments、该章节 roster、review 计数、revision + 章角色快照/章风格。"""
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
        "chapter_characters": _chapter_characters(chapter),
        "chapter_style": _chapter_style(chapter),
    }


def build_speaker_suggestions(store: RunStore, ci: int) -> dict[str, Any]:
    """逐章說話人建議只讀投影（GET 零副作用）。

    1. 載入全書章節 + **章級角色 roster**（``_roster_for_chapter``，與
       ``speaker-batch`` 寫入路徑同一校驗宇宙——建議的 speaker 必須能被既有
       assign 操作接受；roster 來自 Web 層讀 ``analysis.json`` 的 ``characters``
       經章級索引選取，分類器 ``voice_classifier`` 本身不讀 analysis.json）。
    2. 建逐書 voice rules（``build_voice_rules``，確認直引按 roster 過濾）。
    3. 建全書有序 pair 規則（``build_ordered_pair_rules``，同一 quote-span 共現，
       全域先驗唯一 + ``≥2`` distinct anchors；不套 roster，全域碰撞保留）。
    4. 跑確定性匹配器（``suggest_speakers`` + strict pair overlay，章 roster 過濾；
       pair 與既有 decisive 衝突 abstain），過濾到目標章 ``ci``。
    5. 覆寫全書 inspection 視圖（``voice_rules.json``，``speaker → [regex]``，
       decisive 單 cue + 有序 pair 順序近似，**無 anchors**；view-only，
       matcher 不讀回；原子覆寫）。
    回傳 ``{"chapter": ci, "suggestions": [...], "counts": {...}}``。
    章節 JSON 與 events.jsonl 不寫（事件 sink 為 no-op）；唯一的 state 寫入是
    ``voice_rules.json`` derived cache 覆寫（state-hash 比對須排除此檔）。
    章不存在 → ``load_chapter`` 丟 ``FileNotFoundError``（handler 轉 404）。
    """
    roster = _roster_for_chapter(store, ci)
    chapters = store.load_chapters()
    rules = build_voice_rules(chapters, roster)
    pair_rules = build_ordered_pair_rules(chapters)
    full_rules = build_voice_rules(chapters, [])
    dump = rules_to_regex_dump(full_rules, pair_rules)
    # 防禦：MISC 永不進 dump（09-26-misc-speaker-dropdown；巢狀/扁平雙形狀相容，
    # §10 B 起 dump 為 {"speakers": {...}, "__punct__": {...}}）
    dump.get("speakers", dump).pop(MISC_SPEAKER, None)
    write_json_atomic(
        os.path.join(store.run_dir, _VOICE_RULES_FILENAME),
        dump,
    )
    suggestions = suggest_speakers(chapters, roster, rules, pair_rules=pair_rules)
    chapter_suggestions = [s for s in suggestions if s.chapter_index == ci]
    counts = {"suggested": 0, "ambiguous": 0, "weak": 0, "none": 0}
    for s in chapter_suggestions:
        if s.status in counts:
            counts[s.status] += 1
    return {
        "chapter": ci,
        "suggestions": [s.to_dict() for s in chapter_suggestions],
        "counts": counts,
    }


def build_glossary_payload(
    store: RunStore,
    status: str | None = None,
    search: str | None = None,
) -> dict[str, Any]:
    """book-scoped 术语列表（``all_terms`` 含 retired 供检视）+ 逐词 verdict/reason/keep。

    GET 只读：实例化 ``GlossaryStore`` 仅读 DB，不写 state/event。
    ``status`` 过滤（如 ``retired``/``ok``）；``search`` 子串匹配 source/target。
    """
    from .glossary.store import GlossaryStore, review_term_verdict

    manifest = store.load_manifest()
    pair = f"{manifest.get('source_lang', '')}->{manifest.get('target_lang', '')}"
    glossary = GlossaryStore(store.glossary_path)
    terms = glossary.all_terms()

    def _match(term) -> bool:
        if status is not None and term.status != status:
            return False
        if search:
            s = search.lower()
            if s not in term.source.lower() and s not in (term.target or "").lower():
                return False
        return True

    # 預取各 source 的未決衝突數（term_conflicts resolved=0）
    open_counts: dict[str, int] = {}
    for term in terms:
        rows = glossary.conn.execute(
            "SELECT COUNT(*) FROM term_conflicts WHERE source=? AND resolved=0",
            (term.source,),
        ).fetchone()
        open_counts[term.source] = rows[0] if rows else 0

    items = []
    for term in terms:
        if not _match(term):
            continue
        verdict, reason = review_term_verdict(term, pair)
        items.append({
            "source": term.source,
            "target": term.target,
            "reading": term.reading,
            "type": term.type,
            "type_secondary": term.type_secondary,
            "gender": term.gender,
            "aliases": term.aliases,
            "first_chapter": term.first_chapter,
            "note": term.note,
            "status": term.status,
            "provenance": term.provenance,
            "keep": term.keep,
            "open_conflict_count": open_counts.get(term.source, 0),
            "verdict": verdict,
            "reason": reason,
        })
    grep_counts_available, grep_counts = _load_glossary_grep_counts(
        store.run_dir, {item["source"] for item in items}
    )
    return {
        "pair": pair,
        "count": len(items),
        "glossary_revision": _glossary_revision(glossary),
        "terms": items,
        "grep_counts_available": grep_counts_available,
        "grep_counts": grep_counts,
    }


def _load_glossary_grep_counts(
    run_dir: str, live_sources: set[str]
) -> tuple[bool, dict[str, int]]:
    """读取一次候选 CSV 的 grep_count，仅投影当前 live source 的精确匹配键。"""
    path = os.path.join(run_dir, "glossary_candidates.csv")
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            rows = csv.DictReader(handle)
            if not rows.fieldnames or "term" not in rows.fieldnames or "grep_count" not in rows.fieldnames:
                return False, {}
            counts: dict[str, int] = {}
            for row in rows:
                source = row.get("term") or ""
                raw_count = row.get("grep_count")
                if source not in live_sources or raw_count is None:
                    continue
                try:
                    count = int(raw_count)
                except ValueError:
                    continue
                if count >= 0:
                    counts[source] = count
            return True, counts
    except OSError:
        return False, {}


def build_glossary_occurrences(
    store: RunStore,
    term: str,
    skip_reviewed: bool = True,
) -> dict[str, Any]:
    """术语 grep 命中位点（``ch:seg:occ`` 冒号契约）。

    调 ``grep_term`` 扫全书段，回传 Occurrence 清单；GET 只读，零写。
    """
    from .nlp.grep import grep_term

    occurrences = grep_term(term, store.run_dir, skip_reviewed=skip_reviewed)
    items = [
        {
            "index": f"{o.chapter}:{o.segment}:{o.occurrence}",
            "chapter": o.chapter,
            "segment": o.segment,
            "occurrence": o.occurrence,
            "surface": o.surface,
            "snippet": o.snippet,
            "target": o.target,
        }
        for o in occurrences
    ]
    return {"term": term, "count": len(items), "occurrences": items}


def build_glossary_conflicts(store: RunStore, term: str) -> dict[str, Any]:
    """术语冲突只读投影（``term_conflicts`` 行，含未裁决与已裁决）。

    调 ``GlossaryStore.term_conflicts`` 取该术语的冲突记录；GET 只读，零写。
    裁决/合并写路径不在首版（design §2.2）。
    """
    from .glossary.store import GlossaryStore

    glossary = GlossaryStore(store.glossary_path)
    rows = glossary.term_conflicts(term)
    items = [
        {
            "id": r.get("id"),
            "source": r.get("source"),
            "existing_target": r.get("existing_target"),
            "proposed_target": r.get("proposed_target"),
            "chapter": r.get("chapter"),
            "note": r.get("note"),
            "resolved": bool(r.get("resolved")),
            "created_at": r.get("created_at"),
        }
        for r in rows
    ]
    return {"term": term, "count": len(items), "conflicts": items}


def _resolve_canonical(speaker: str, roster: list[dict[str, Any]]) -> str:
    """把说话人名称规范化为 canonical source（精确 source 或唯一 alias）。"""
    if speaker == MISC_SPEAKER:
        return MISC_SPEAKER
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
    sources.add(MISC_SPEAKER)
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


def _parse_query(query: str) -> dict[str, str]:
    """解析查询串为 {key: value}（每键取首个值）。"""
    from urllib.parse import parse_qsl

    result: dict[str, str] = {}
    for key, value in parse_qsl(query):
        result.setdefault(key, value)
    return result


def _glossary_revision(gstore: Any) -> str:
    """glossary revision = 全库 ``max(updated_at)``（写请求 stale 守衛依据）。

    每次 ``upsert_term`` 会刷新 ``updated_at``，故 revision 随写操作单调变化；
    写请求携带的 revision 与当前值不符 → 409 stale，零写入。
    """
    row = gstore.conn.execute("SELECT MAX(updated_at) FROM glossary").fetchone()
    val = row[0] if row is not None else None
    return str(val) if val is not None else "0"


def _parse_idx_list_to_selected(idx_list: list[Any]) -> list[dict[str, Any]]:
    """把 ``ch:seg:occ`` 字符串清单解析为 selected 位点清单。

    每项必须为三段整数字符串（冒号契约）；畸形项抛 ``ValueError``（handler 转 400）。
    """
    selected: list[dict[str, Any]] = []
    for idx in idx_list:
        if not isinstance(idx, str):
            raise ValueError(f"idx 元素必须是字符串：{idx!r}")
        parts = idx.split(":")
        if len(parts) != 3:
            raise ValueError(f"idx 须为 ch:seg:occ 三段：{idx!r}")
        try:
            ch, seg, oc = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            raise ValueError(f"idx 三段须为整数：{idx!r}")
        selected.append({"chapter": ch, "segment": seg, "occurrence": oc})
    return selected


def _build_existing_term_context(existing: Any) -> str:
    """把既有术语条目渲染为 LLM 可读文本摘要（refine research 的 existing 上下文）。

    沿用 CLI ``glossary refine`` 的 existing 文本构造；无既有条目回空串。
    """
    if existing is None:
        return ""
    parts = [f"source: {existing.source}", f"target: {existing.target}"]
    if existing.reading:
        parts.append(f"reading: {existing.reading}")
    if existing.type:
        parts.append(f"type: {existing.type}")
    if existing.aliases:
        parts.append(f"aliases: {', '.join(existing.aliases)}")
    if existing.note:
        parts.append(f"note: {existing.note}")
    return "\n".join(parts)


class SpeechWebHandler(BaseHTTPRequestHandler):
    """同源服务已构建静态资产与 JSON API 的 HTTP handler。"""

    store: RunStore
    static_dir: str
    book_title: str
    refiner: Any  # 可选：注入的 Refiner（LLM 深度研究）；None 时 refine 端点回 503

    def _json(self, code: int, data: Any) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _log_web_error(
        self,
        endpoint: str,
        *,
        term: str | None = None,
        code: str = "unknown",
        message: str = "",
        revision: Any = None,
    ) -> dict:
        """记录 web 端点错误到 events.jsonl，回 {code, log_event, log_ts} 供前端展示。

        行字段（design §3.2）：endpoint（refine_research|refine_apply）/ term /
        code / message(≤200字) / revision；term/revision 缺省时省略。
        日志失败静默吞掉（不阻断错误响应本身）。
        """
        ts = datetime.now().astimezone().isoformat(timespec="seconds")
        fields: dict[str, Any] = {
            "endpoint": endpoint,
            "code": code,
            "message": (message or "")[:200],
            "channel": "web",
        }
        if term:
            fields["term"] = term
        if revision is not None:
            fields["revision"] = revision
        try:
            self.store.log_event("web_error", **fields)
        except Exception:  # noqa: BLE001 - 日志失败不得阻断错误响应
            pass
        return {"code": code, "log_event": "web_error", "log_ts": ts}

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
        if path.startswith("/api/v1/chapters/") and path.endswith("/speaker-suggestions"):
            # 逐章说话人建议只读投影（GET 零副作用）
            ci_raw = path[len("/api/v1/chapters/"):-len("/speaker-suggestions")]
            try:
                ci = int(ci_raw)
            except ValueError:
                self._json(400, {"error": f"非法章节索引：{ci_raw}"})
                return
            try:
                self._json(200, build_speaker_suggestions(self.store, ci))
            except (OSError, KeyError, ValueError) as exc:
                self._json(404, {"error": f"章节 {ci_raw} 不存在：{exc}"})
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
        if path == "/api/v1/glossary":
            # 术语列表（book-scoped all_terms + 逐词 verdict/reason/keep）；GET 零副作用
            query = self.path.split("?", 1)[1] if "?" in self.path else ""
            params = _parse_query(query)
            status = params.get("status")
            search = params.get("search")
            self._json(200, build_glossary_payload(self.store, status=status, search=search))
            return
        if path.startswith("/api/v1/glossary/") and path.endswith("/occurrences"):
            # 术语 grep 命中位点（ch:seg:occ 冒号契约）；GET 零副作用
            from urllib.parse import unquote
            term = unquote(path[len("/api/v1/glossary/"):-len("/occurrences")])
            query = self.path.split("?", 1)[1] if "?" in self.path else ""
            params = _parse_query(query)
            skip_reviewed = params.get("skip_reviewed", "1") not in ("0", "false", "False")
            self._json(200, build_glossary_occurrences(self.store, term, skip_reviewed=skip_reviewed))
            return
        if path.startswith("/api/v1/glossary/") and path.endswith("/conflicts"):
            # 术语冲突只读投影（term_conflicts 行）；GET 零副作用
            from urllib.parse import unquote
            term = unquote(path[len("/api/v1/glossary/"):-len("/conflicts")])
            self._json(200, build_glossary_conflicts(self.store, term))
            return
        if path.startswith("/api/"):
            # API 路径不落入 SPA fallback（design.md 契约）
            self._json(404, {"error": "unknown API"})
            return
        # 非 API 路径 → 静态资产 / SPA fallback
        self._serve_static(path)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/api/v1/glossary/fix":
            self._handle_glossary_fix()
            return
        if path == "/api/v1/glossary/resolve":
            self._handle_glossary_resolve()
            return
        if path == "/api/v1/glossary/retire":
            self._handle_glossary_retire()
            return
        if path == "/api/v1/glossary/nlp-fix-apply":
            self._handle_glossary_nlp_fix_apply()
            return
        if path == "/api/v1/glossary/refine/research":
            self._handle_glossary_refine_research()
            return
        if path == "/api/v1/glossary/refine/apply":
            self._handle_glossary_refine_apply()
            return
        if path == "/api/v1/glossary/confirm":
            self._handle_glossary_confirm()
            return
        if path == "/api/v1/glossary/unconfirm":
            self._handle_glossary_unconfirm()
            return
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

    def _handle_glossary_fix(self) -> None:
        """POST /api/v1/glossary/fix：单词 fix_all 语义（validate→upsert+keep+canonical+NER）。

        revision 守衛（glossary.db 只读，不符 409 零写入）；校验失败 400 零写入；
        ``fix_all`` 内部自管锁（``apply_manual_ner`` 取 ``store.lock``，fcntl 不可重入，
        故 handler 不预持 run 锁）；成功写库 + 逐操作事件（provenance=human, channel=web）。
        """
        from .glossary.review_loop import fix_all
        from .glossary.store import GlossaryStore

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

        term = payload.get("term")
        if not isinstance(term, str) or not term.strip():
            self._json(400, {"error": "term 必填且非空"})
            return
        term = term.strip()

        idx_list = payload.get("idx") or []
        if not isinstance(idx_list, list):
            self._json(400, {"error": "idx 必须是字符串列表"})
            return

        gstore = GlossaryStore(self.store.glossary_path)
        current_rev = _glossary_revision(gstore)
        if payload.get("revision") != current_rev:
            self._json(409, {"status": "stale", "revision": current_rev})
            return
        try:
            selected = _parse_idx_list_to_selected(idx_list)
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
            return
        try:
            result = fix_all(
                gstore,
                term=term,
                target=payload.get("target") or "",
                type=payload.get("type") or "",
                subtype=payload.get("subtype") or "",
                note=payload.get("note") or "",
                gender=payload.get("gender") or "",
                extra=payload.get("extra") or "",
                alias_to=payload.get("alias_to") or "",
                canonical=bool(payload.get("canonical")),
                selected=selected,
                run_dir=self.store.run_dir,
                provenance="human",
            )
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
            return
        self.store.log_event(
            "glossary_fix",
            term=term,
            upsert_result=result.upsert_result,
            keep_set=result.keep_set,
            occurrences_written=result.occurrences_written,
            channel="web",
            provenance="human",
        )
        self._json(200, {
            "status": "applied",
            "term": term,
            "upsert_result": result.upsert_result,
            "keep_set": result.keep_set,
            "canonical_updated": result.canonical_updated,
            "occurrences_written": result.occurrences_written,
            "revision": _glossary_revision(gstore),
        })

    def _handle_glossary_resolve(self) -> None:
        """POST /api/v1/glossary/resolve：人工采纳最终译法并清除未决冲突。

        守衛鏈：術語存在（404）→ 未退役（400）→ 存在未決衝突（400，無衝突可裁決）→ revision 一致（409）。
        守衛只加在 Web handler（CLI 共用 ``resolver.resolve`` 不動）；任一守衛違反皆零寫入。
        成功：``resolver.resolve`` 選定最終 target、關閉同 source 未決紀錄、置 status=ok（不設 keep）；
        事件 ``glossary_resolve``，provenance=human, channel=web。
        """
        from .glossary import resolver
        from .glossary.store import GlossaryStore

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

        term = payload.get("term")
        if not isinstance(term, str) or not term.strip():
            self._json(400, {"error": "term 必填且非空"})
            return
        target = payload.get("target")
        if not isinstance(target, str) or not target.strip():
            self._json(400, {"error": "target 必填且非空"})
            return

        term = term.strip()
        gstore = GlossaryStore(self.store.glossary_path)
        existing = gstore.get_term(term)
        if existing is None:
            self._json(404, {"error": "術語不存在"})
            return
        if existing.status == "retired":
            self._json(400, {"error": "術語已退役，不可裁決"})
            return
        open_count = gstore.conn.execute(
            "SELECT COUNT(*) FROM term_conflicts WHERE source=? AND resolved=0", (term,)
        ).fetchone()[0]
        if open_count == 0:
            self._json(400, {"error": "無未決衝突可裁決"})
            return
        current_rev = _glossary_revision(gstore)
        if payload.get("revision") != current_rev:
            self._json(409, {"status": "stale", "revision": current_rev})
            return
        try:
            resolver.resolve(gstore, term, target)
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
            return
        # R2：裁決只選定最終 target、關閉同 source 未決紀錄、置 status=ok（不設 keep）

        self.store.log_event(
            "glossary_resolve",
            term=term,
            channel="web",
            provenance="human",
        )
        self._json(
            200,
            {"status": "applied", "term": term, "revision": _glossary_revision(gstore)},
        )

    def _handle_glossary_nlp_fix_apply(self) -> None:
        """POST /api/v1/glossary/nlp-fix-apply：web 选集回放，回 5 计数。

        F2：先对 ALL 行做纯校验（``validate_pack_row``，无 DB），任一非法 → 400 零写入零事件。
        F1：web 行经 manual validate+upsert 路径（同 ``/glossary/fix`` 的 ``fix_all``），
        使 DB type 与 NER type 一致；no-DB 行走 no_db claim 路径。
        revision 守衛（glossary.db 只读，不符 409 零写入）；成功写库 + 事件（provenance=human, channel=web）。
        """
        from .glossary.review_loop import fix_all
        from .glossary.store import GlossaryStore
        from .nlp.fix_io import (
            _save_nodb_claim,
            _write_nodb_occurrences,
            parse_idx_list,
            validate_pack_row,
        )
        from .nlp.ledger import MANUAL_DICT_FILE, load_manual_dicts, write_manual_dicts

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

        rows = payload.get("rows")
        if not isinstance(rows, list):
            self._json(400, {"error": "rows 必须是列表"})
            return

        # F2：pre-validate ALL 行（纯校验，无 DB 写入）；任一非法 → 400 零写入零事件。
        for row in rows:
            reason = validate_pack_row(row)
            if reason:
                self._json(400, {"error": f"invalid_row:{reason}"})
                return

        gstore = GlossaryStore(self.store.glossary_path)
        current_rev = _glossary_revision(gstore)
        if payload.get("revision") != current_rev:
            self._json(409, {"status": "stale", "revision": current_rev})
            return

        # 预扫描：同 term 同时有 normal 与 no-DB 行 → collision（DB-backed wins）。
        normal_terms: set[str] = set()
        nodb_terms: set[str] = set()
        for row in rows:
            term = (row.get("term") or "").strip()
            if not term:
                continue
            if (row.get("no_db") or "").strip() == "1":
                nodb_terms.add(term)
            else:
                normal_terms.add(term)
        collision_terms = normal_terms & nodb_terms

        manual_path = os.path.join(self.store.run_dir, MANUAL_DICT_FILE)
        manual = load_manual_dicts(manual_path)

        upserted = 0
        ner_applied = 0
        no_db_claims = 0
        collisions = 0
        skipped = 0

        for row in rows:
            term = (row.get("term") or "").strip()
            if not term:
                skipped += 1
                continue
            is_no_db = (row.get("no_db") or "").strip() == "1"
            if is_no_db:
                if term in collision_terms:
                    collisions += 1
                    continue
                _save_nodb_claim(manual_path, manual, row)
                no_db_claims += 1
                idx_str = (row.get("idx") or "").strip()
                if idx_str:
                    selected = parse_idx_list(idx_str)
                    if selected:
                        ner_applied += _write_nodb_occurrences(
                            self.store.run_dir,
                            term,
                            selected,
                            extra=row.get("extra") or "",
                            alias_to=row.get("alias_to") or "",
                            row=row,
                        )
                continue
            # F1：normal 行走 manual validate+upsert 路径（同 fix 端点），DB type 与 NER type 一致。
            selected = parse_idx_list((row.get("idx") or "").strip())
            try:
                result = fix_all(
                    gstore,
                    term=term,
                    target=row.get("target") or "",
                    type=row.get("type") or "",
                    subtype=row.get("subtype") or "",
                    gender=row.get("gender") or "",
                    extra=row.get("extra") or "",
                    alias_to=row.get("alias_to") or "",
                    canonical=bool(row.get("canonical")),
                    selected=selected,
                    run_dir=self.store.run_dir,
                    provenance="human",
                )
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
                return
            if result.upsert_result == "rejected":
                skipped += 1
                continue
            upserted += 1
            ner_applied += result.occurrences_written

        if no_db_claims:
            write_manual_dicts(manual_path, manual)

        self.store.log_event(
            "glossary_nlp_fix",
            upserted=upserted,
            ner_applied=ner_applied,
            no_db_claims=no_db_claims,
            collisions=collisions,
            skipped=skipped,
            channel="web",
            provenance="human",
        )
        self._json(200, {
            "status": "applied",
            "upserted": upserted,
            "ner_applied": ner_applied,
            "no_db_claims": no_db_claims,
            "collisions": collisions,
            "skipped": skipped,
            "revision": _glossary_revision(gstore),
        })

    def _handle_glossary_retire(self) -> None:
        """POST /api/v1/glossary/retire：人工软删除术语，保留历史记录。"""
        from .glossary.store import GlossaryStore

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

        term = payload.get("term")
        if not isinstance(term, str) or not term.strip():
            self._json(400, {"error": "term 必填且非空"})
            return
        term = term.strip()
        gstore = GlossaryStore(self.store.glossary_path)
        current_rev = _glossary_revision(gstore)
        if payload.get("revision") != current_rev:
            self._json(409, {"status": "stale", "revision": current_rev})
            return
        if not gstore.retire_term(term, note_append="web_retire"):
            self._json(404, {"error": "术语不存在"})
            return
        self.store.log_event(
            "glossary_retire",
            term=term,
            channel="web",
            provenance="human",
        )
        self._json(200, {"status": "applied", "term": term, "revision": _glossary_revision(gstore)})

    def _handle_glossary_refine_research(self) -> None:
        """POST /api/v1/glossary/refine/research：LLM 深度研究术语，回 proposal（零写库）。

        无 refiner（未注入 LLM client）→ 503；LLM 失败回 None → 200 no_suggestion。
        零 db/state 写入（research 只读，不 upsert）。
        """
        from .glossary.store import GlossaryStore

        if self.refiner is None:
            log_info = self._log_web_error(
                "refine_research", code="refiner_unconfigured", message="refine 未配置（无 LLM client）"
            )
            self._json(503, {"error": "refine 未配置（无 LLM client）", **log_info})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            log_info = self._log_web_error(
                "refine_research", code="invalid_content_length", message="Content-Length 非法"
            )
            self._json(400, {"error": "Content-Length 非法", **log_info})
            return
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            log_info = self._log_web_error(
                "refine_research", code="invalid_json", message="请求体不是合法 JSON"
            )
            self._json(400, {"error": "请求体不是合法 JSON", **log_info})
            return
        term = payload.get("term")
        if not isinstance(term, str) or not term.strip():
            log_info = self._log_web_error(
                "refine_research", code="missing_term", message="term 必填且非空"
            )
            self._json(400, {"error": "term 必填且非空", **log_info})
            return
        term = term.strip()

        gstore = GlossaryStore(self.store.glossary_path)
        existing = gstore.get_term(term)
        existing_text = _build_existing_term_context(existing)
        # run_dir 已在 start_speech_web 啟動時一次性注入（refiner.run_dir）
        try:
            suggestion = self.refiner.research(term, existing_text, store=gstore)
        except ValueError as e:
            log_info = self._log_web_error(
                "refine_research", term=term, code=str(e), message=str(e)
            )
            self._json(400, {"error": str(e), **log_info})
            return
        except Exception as e:  # noqa: BLE001 - research 异常兜底转 500（此前裸奤断连接）
            log_info = self._log_web_error(
                "refine_research", term=term, code="llm_error", message=str(e)
            )
            self._json(500, {"error": str(e), **log_info})
            return
        if suggestion is None:
            self._json(200, {"status": "no_suggestion", "term": term})
            return
        # proposal：confirm 步骤所需字段（type/subtype/gender 取既有术语，缺省回退）
        proposal = {
            "source": suggestion.source,
            "target": suggestion.target,
            "reading": suggestion.reading,
            "type": existing.type if existing is not None else "TERM",
            "subtype": existing.type_secondary if existing is not None else "",
            "gender": existing.gender if existing is not None else "",
            "aliases": list(suggestion.aliases),
            "note": suggestion.note,
            "rationale": suggestion.rationale,
        }
        self._json(200, {"status": "proposed", "term": term, "proposal": proposal})

    def _handle_glossary_refine_apply(self) -> None:
        """POST /api/v1/glossary/refine/apply：人工 confirm 后 upsert 落库（R2/R3：不設 keep）。

        需 confirm===true（否则 400）；revision 不符 → 409 零写入；
        经 ``refiner.apply``（upsert 路径）；``upsert_result=conflict`` 時清 keep=0，其餘不動 keep；事件 provenance=human, channel=web。
        """
        from .glossary.refiner import NOTE_MAX_LEN, RefineSuggestion
        from .glossary.store import GlossaryStore

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            log_info = self._log_web_error(
                "refine_apply", code="invalid_content_length", message="Content-Length 非法"
            )
            self._json(400, {"error": "Content-Length 非法", **log_info})
            return
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            log_info = self._log_web_error(
                "refine_apply", code="invalid_json", message="请求体不是合法 JSON"
            )
            self._json(400, {"error": "请求体不是合法 JSON", **log_info})
            return

        # term 尽力提取（供 web_error 行定位；body 结构不完整时省略）。
        _proposal = payload.get("proposal")
        _term_hint = (
            _proposal.get("source")
            if isinstance(_proposal, dict) and isinstance(_proposal.get("source"), str)
            else None
        )

        if self.refiner is None:
            log_info = self._log_web_error(
                "refine_apply",
                term=_term_hint,
                code="refiner_unconfigured",
                message="refine 未配置（无 LLM client）",
            )
            self._json(503, {"error": "refine 未配置（无 LLM client）", **log_info})
            return
        if payload.get("confirm") is not True:
            log_info = self._log_web_error(
                "refine_apply", term=_term_hint, code="missing_confirm", message="需 confirm=true 才落库"
            )
            self._json(400, {"error": "需 confirm=true 才落库", **log_info})
            return
        proposal = payload.get("proposal")
        if not isinstance(proposal, dict):
            log_info = self._log_web_error(
                "refine_apply", term=_term_hint, code="invalid_proposal", message="proposal 必须是对象"
            )
            self._json(400, {"error": "proposal 必须是对象", **log_info})
            return
        source = proposal.get("source")
        target = proposal.get("target")
        if not isinstance(source, str) or not source.strip():
            log_info = self._log_web_error(
                "refine_apply", code="missing_source", message="proposal.source 必填且非空"
            )
            self._json(400, {"error": "proposal.source 必填且非空", **log_info})
            return

        gstore = GlossaryStore(self.store.glossary_path)
        current_rev = _glossary_revision(gstore)
        if payload.get("revision") != current_rev:
            log_info = self._log_web_error(
                "refine_apply",
                term=source.strip(),
                code="stale_revision",
                message=f"revision 不符（当前 {current_rev}）",
                revision=current_rev,
            )
            self._json(409, {"status": "stale", "revision": current_rev, **log_info})
            return

        def _str(value: Any) -> str:
            return value if isinstance(value, str) else ""

        note = _str(proposal.get("note"))
        note_truncated = len(note) > NOTE_MAX_LEN
        # note_only：僅寫備註/別名——target 對齊既有条目，強制走 unchanged 合併分支
        # （store.py 的 unchanged 分支只寫 reading/gender/aliases/note，不改 target）。
        existing = gstore.get_term(source.strip())
        note_only = payload.get("note_only") is True
        target_value = _str(target)
        if note_only and existing is not None:
            target_value = existing.target

        suggestion = RefineSuggestion(
            source=source.strip(),
            target=target_value,
            reading=_str(proposal.get("reading")),
            aliases=[a for a in (proposal.get("aliases") or []) if isinstance(a, str)],
            note=note,
            rationale=_str(proposal.get("rationale")),
        )
        try:
            result = self.refiner.apply(gstore, suggestion)
            # R3：研議新衝突清確認——僅 conflict 時清 keep=0；研究／備註／note_only／
            # 同譯一律不動 keep（AC3「不動」= 保留原值，非隱式 confirm；R2 確認只走 confirm 端點）
            if result == "conflict":
                gstore.set_keep(suggestion.source, False)
        except ValueError as e:
            log_info = self._log_web_error(
                "refine_apply",
                term=suggestion.source,
                code=str(e),
                message=str(e),
                revision=current_rev,
            )
            self._json(400, {"error": str(e), **log_info})
            return
        self.store.log_event(
            "glossary_refine",
            term=suggestion.source,
            upsert_result=result,
            note_only=note_only,
            channel="web",
            provenance="human",
        )
        self._json(200, {
            "status": "applied",
            "term": suggestion.source,
            "upsert_result": result,
            "keep_set": False,  # refine 永不設 keep（R2/R3）；conflict 時僅清零
            "note_truncated": note_truncated,
            "revision": _glossary_revision(gstore),
        })

    def _handle_glossary_confirm(self) -> None:
        """POST /api/v1/glossary/confirm：人工確認術語（只置 keep=1，不改其他欄位）。

        守衛鏈：術語存在（404）→ 未退役（400）→ 未決衝突數 = 0（400）→ revision 一致（409）。
        成功：``set_keep(term, True)``；事件 ``glossary_confirm``，provenance=human, channel=web。
        """
        from .glossary.store import GlossaryStore

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._json(400, {"error": "Content-Length 非法"})
            return
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._json(400, {"error": "請求體不是合法 JSON"})
            return

        term = payload.get("term")
        if not isinstance(term, str) or not term.strip():
            self._json(400, {"error": "term 必填且非空"})
            return
        term = term.strip()

        gstore = GlossaryStore(self.store.glossary_path)
        existing = gstore.get_term(term)
        if existing is None:
            self._json(404, {"error": "術語不存在"})
            return
        if existing.status == "retired":
            self._json(400, {"error": "術語已退役"})
            return
        open_count = gstore.conn.execute(
            "SELECT COUNT(*) FROM term_conflicts WHERE source=? AND resolved=0", (term,)
        ).fetchone()[0]
        if open_count > 0:
            self._json(400, {"error": f"尚有 {open_count} 筆未決衝突，請先處理"})
            return
        current_rev = _glossary_revision(gstore)
        if payload.get("revision") != current_rev:
            self._json(409, {"status": "stale", "revision": current_rev})
            return
        gstore.set_keep(term, True)
        self.store.log_event(
            "glossary_confirm",
            term=term,
            channel="web",
            provenance="human",
        )
        self._json(200, {"status": "applied", "term": term, "revision": _glossary_revision(gstore)})

    def _handle_glossary_unconfirm(self) -> None:
        """POST /api/v1/glossary/unconfirm：取消人工確認（只置 keep=0，不改其他欄位）。

        守衛鏈同 confirm：術語存在（404）→ 未退役（400）→ 未決衝突數 = 0（400）→ revision 一致（409）。
        成功：``set_keep(term, False)``；事件 ``glossary_unconfirm``，provenance=human, channel=web。
        """
        from .glossary.store import GlossaryStore

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._json(400, {"error": "Content-Length 非法"})
            return
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._json(400, {"error": "請求體不是合法 JSON"})
            return

        term = payload.get("term")
        if not isinstance(term, str) or not term.strip():
            self._json(400, {"error": "term 必填且非空"})
            return
        term = term.strip()

        gstore = GlossaryStore(self.store.glossary_path)
        existing = gstore.get_term(term)
        if existing is None:
            self._json(404, {"error": "術語不存在"})
            return
        if existing.status == "retired":
            self._json(400, {"error": "術語已退役"})
            return
        open_count = gstore.conn.execute(
            "SELECT COUNT(*) FROM term_conflicts WHERE source=? AND resolved=0", (term,)
        ).fetchone()[0]
        if open_count > 0:
            self._json(400, {"error": f"尚有 {open_count} 筆未決衝突，請先處理"})
            return
        current_rev = _glossary_revision(gstore)
        if payload.get("revision") != current_rev:
            self._json(409, {"status": "stale", "revision": current_rev})
            return
        gstore.set_keep(term, False)
        self.store.log_event(
            "glossary_unconfirm",
            term=term,
            channel="web",
            provenance="human",
        )
        self._json(200, {"status": "applied", "term": term, "revision": _glossary_revision(gstore)})

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        """静默默认访问日志，避免污染 CLI 控制台。"""
        return None


#: `web` 服务默认端口（硬编码复用：iPad 书签/Tailscale URL 重启不变；
#: 与 `frontend/vite.config.ts` proxy target 对齐）。
DEFAULT_WEB_PORT = 4569


def _candidate_urls(port: int) -> list[tuple[str, str]]:
    """枚举本机 IPv4 地址（含 100.* Tailscale），返回 (ip, label) 列表。

    100.* 优先标注为 "tailscale"，其余为 "lan"。
    """
    import socket

    candidates: list[tuple[str, str]] = []
    try:
        for info in socket.getaddrinfo(None, None, socket.AF_INET, socket.SOCK_STREAM):
            addr = str(info[4][0])
            if not addr:
                continue
            if addr.startswith("100."):
                candidates.append((addr, "tailscale"))
            elif not addr.startswith("127."):
                candidates.append((addr, "lan"))
    except OSError:
        pass
    # 去重保序
    seen: set[str] = set()
    deduped: list[tuple[str, str]] = []
    for ip, label in candidates:
        if ip not in seen:
            seen.add(ip)
            deduped.append((ip, label))
    # tailscale 优先
    deduped.sort(key=lambda x: 0 if x[1] == "tailscale" else 1)
    return deduped


def start_speech_web(
    store: RunStore,
    static_dir: str,
    port: int = 0,
    open_browser: bool = True,
    refiner: Any = None,
    host: str = "127.0.0.1",
) -> tuple[ThreadingHTTPServer, str]:
    """启动本地审校 Web 服务；成功监听后按开关打开浏览器。

    默认绑定 ``127.0.0.1``（loopback）；传 ``host="0.0.0.0"`` 可对外监听
    （LAN / Tailscale 可达）。返回 ``(server, url)``；``url`` 为实际监听地址。
    ``refiner`` 可选：注入的 ``Refiner``（LLM 深度研究）；不传时 refine 端点回 503。
    """
    if refiner is not None:
        # 啟動時一次性注入 run 目錄（避免共享 handler 物件上的每次請求賦值）
        refiner.run_dir = store.run_dir
    handler = type(
        "_BoundSpeechWebHandler",
        (SpeechWebHandler,),
        {"store": store, "static_dir": static_dir, "refiner": refiner},
    )
    server = ThreadingHTTPServer((host, port), handler)
    actual_port = server.server_address[1]
    if host == "0.0.0.0":
        # 对外监听：URL 用实际端口，候选 IP 由 CLI 层打印
        url = f"http://<host>:{actual_port}"
    else:
        url = f"http://{host}:{actual_port}"
    if open_browser:
        webbrowser.open_new_tab(url)
    return server, url
