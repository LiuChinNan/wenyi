"""編者註記產生流程（editor notes run）：偵測 → 生成 → 三閘 → 寫 `Segment.meta`。

單一 SSOT：`trans-novel editor-notes` 指令與 `run_steps` 的 `notes` step 都只呼叫
:func:`run_editor_notes`，禁止兩套實現。

契約（10-28-editor-notes-layer；10-29 hardening 修訂）：
  * **不動正文**：本模組只寫 `meta["editor_notes"]`，`target`/`source`/`polished`
    一律不碰（譯文契約與潤色等長契約零接觸）。
  * **不依賴 review**：註記只需要定稿譯文（translate＋polish）；`notes` step 在
    review **之前**執行（2026-10-29 主上定案）。
  * **幂等替換（(段, kind) 粒度）**：只有本輪**該段該 kind 生成成功**才換掉舊註記；
    LLM 失敗／JSON 壞形一律保留既有註記（防已付費產物被一次 provider 故障清空）；
    未啟用 kind 的既有註記原樣保留（關掉 preset 不清除既有資料，渲染端負責過濾）。
  * **零 LLM 短路**：`Config.enabled_editor_note_kinds()` 為空（總閘關閉或分閘全關）
    → 直接回 summary，不讀章、不呼叫模型。
  * **失敗不中斷管線**：LLM 失敗由 Agent 契約回退空結果並記事件；該章沒有新註記時
    只是維持原狀，管線繼續下一章。
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from ..agents.char_index import select_chapter_characters
from ..agents.editor_notes import (
    EDITOR_NOTE_PRESETS,
    MAX_SEGS_PER_BATCH,
    EditorNote,
    EditorNoteAgent,
    EditorNoteContext,
    EditorNotePreset,
    note_fingerprint,
    note_is_fresh,
)
from ..agents.prompts import NOTE_CONTEXT_WINDOW
from ..ingest.models import Chapter, Segment
from .runstore import RunStore
from .runtime import PipelineRuntime, ProgressFn

__all__ = ["EditorNotesService", "run_editor_notes"]


def _note_segments(chapter: Chapter) -> list[Segment]:
    """待註記段：text 段且已有非空定稿譯文。

    沒有 `target` 的段代表尚未翻譯，補註記無意義（也無法對照「讀者讀到什麼」）。
    """
    return [seg for seg in chapter.text_segments if (seg.target or "").strip()]


def _pack_batches(segments: Sequence[Segment], budget: int) -> list[list[Segment]]:
    """按字元預算 + 段數上限把段保序打包成連續批（偵測批與生成批共用）。

    分批粒度選擇：**逐章內連續打包**（不是全書一批、也不是單章固定一批）。
    理由：偵測與生成都要同時看原文與定稿譯文，輸入成本隨兩側長度成長；
    ``config.segment.max_chars_per_batch``（翻譯共用值）作用在 ``len(source)+len(target)``
    合計字元，並以 :data:`MAX_SEGS_PER_BATCH` 封頂避免 CJK JSON 輸出截斷。
    """
    batches: list[list[Segment]] = []
    current: list[Segment] = []
    size = 0
    for seg in segments:
        cost = len(seg.source) + len(seg.target or "")
        if current and (size + cost > budget or len(current) >= MAX_SEGS_PER_BATCH):
            batches.append(current)
            current, size = [], 0
        current.append(seg)
        size += cost
    if current:
        batches.append(current)
    return batches


def count_chapter_notes(
    chapter: Chapter,
    only_kinds: frozenset[str] | None = None,
) -> dict[str, int]:
    """統計一章既有編者註記（逐 kind；非 dict 條目計為 ``<invalid>``）。

    ``only_kinds`` 非 None 時只計該集內的 kind（預覽閘要報「將清除」的精確數，
    與 :func:`clear_chapter_notes` 的範圍一致）。
    """
    counts: dict[str, int] = {}
    for seg in chapter.segments:
        raw = seg.meta.get("editor_notes")
        if not isinstance(raw, list):
            continue
        for item in raw:
            kind = item.get("kind") if isinstance(item, dict) else None
            if isinstance(kind, str) and (only_kinds is None or kind in only_kinds):
                counts[kind] = counts.get(kind, 0) + 1
            elif not isinstance(kind, str) and only_kinds is None:
                # 無效條目：clear 不刪（保留），故 only_kinds 過濾時不計入「將清除」數。
                counts["<invalid>"] = counts.get("<invalid>", 0) + 1
    return counts


def clear_chapter_notes(
    chapter: Chapter,
    enabled_kinds: frozenset[str],
) -> dict[str, int]:
    """就地移除一章中**啟用 kind** 的既有註記，回傳逐 kind 清除數（不落盤）。

    `--clear`（10-29-editor-notes-clear）語義：非啟用 kind 的註記一律保留
    （對齊 `_apply_notes` 的「降級不刪」）。清空後不留空 list（`pop` 掉鍵）。
    """
    cleared: dict[str, int] = {}
    for seg in chapter.segments:
        # 指紋一併清掉（2026-11-01）：否則 --clear 之後 hash 仍新鮮 → 整章被跳過。
        hashes = seg.meta.get("editor_notes_hashes")
        if isinstance(hashes, dict):
            kept_hashes = {k: v for k, v in hashes.items() if k not in enabled_kinds}
            if kept_hashes:
                seg.meta["editor_notes_hashes"] = kept_hashes
            else:
                seg.meta.pop("editor_notes_hashes", None)
        raw = seg.meta.get("editor_notes")
        if not isinstance(raw, list):
            continue
        kept: list[Any] = []
        for item in raw:
            kind = item.get("kind") if isinstance(item, dict) else None
            if isinstance(kind, str) and kind in enabled_kinds:
                cleared[kind] = cleared.get(kind, 0) + 1
                continue
            kept.append(item)
        if kept:
            seg.meta["editor_notes"] = kept
        else:
            seg.meta.pop("editor_notes", None)
    return cleared


def _apply_notes(
    chapter: Chapter,
    generated: dict[int, list[EditorNote]],
    enabled_kinds: frozenset[str],
    succeeded: dict[int, set[str]],
) -> tuple[int, int, bool]:
    """把本輪註記寫回章內各段 meta，回傳 ``(寫入數, 替換掉數, 是否有變更)``。

    ``succeeded`` 是本輪**該段該 kind 真的生成成功**的集合，決定幂等替換的範圍
    （(段, kind) 粒度；見 10-29 hardening P0）：

    * 生成成功且模型給註記 → 換成新註記（舊的計入替換數）；
    * 生成成功但模型不給 → 視為「判定不需要」，舊註記移除；
    * **生成失敗（LLM 失敗／JSON 壞形）或該段未被判為候選 → 舊註記原樣保留**，
      否則 provider 掛掉一次就會把已付費的註記清空；
    * 不在啟用集的 kind 註記一律保留（降級不刪）。

    清空後不留空 list（`pop` 掉鍵，狀態整潔）。
    """
    written = 0
    replaced = 0
    changed = False
    for seg in chapter.segments:
        old_raw = seg.meta.get("editor_notes")
        old = old_raw if isinstance(old_raw, list) else []
        ok_kinds = succeeded.get(seg.index, frozenset())
        kept: list[dict[str, Any]] = []
        for item in old:
            if not isinstance(item, dict):
                continue
            kind = item.get("kind")
            if isinstance(kind, str) and kind in ok_kinds:
                replaced += 1
                continue
            kept.append(item)
        notes = generated.get(seg.index) or []
        written += len(notes)
        merged = kept + [note.model_dump() for note in notes]
        if merged == old:
            continue
        changed = True
        if merged:
            seg.meta["editor_notes"] = merged
        else:
            seg.meta.pop("editor_notes", None)
    return written, replaced, changed


@dataclass(frozen=True)
class ChapterNotes:
    """一章的註記工作結果（worker 回傳值；``error`` 非空代表該章讀取失敗）。"""

    chapter: int
    segments: int = 0
    candidates: int = 0
    generated: dict[int, list[EditorNote]] = field(default_factory=dict)
    succeeded: dict[int, set[str]] = field(default_factory=dict)
    error: str | None = None
    # 負向快取（2026-11-01）：偵測**成功**但判定「這段不需要該 kind」→ 寫入 hash，
    # 下次不再重偵測。失敗（ok=False）不寫，避免一次故障造成永久跳過。
    negative: dict[int, set[str]] = field(default_factory=dict)


def _collect_chapter(
    agent: EditorNoteAgent,
    targets: Sequence[Segment],
    presets: Sequence[EditorNotePreset],
    enabled_kinds: frozenset[str],
    budget: int,
    context: EditorNoteContext | None = None,
) -> tuple[int, dict[int, list[EditorNote]], dict[int, set[str]], dict[int, set[str]]]:
    """跑一批待註記段的偵測＋生成（**只讀段、只呼叫 LLM**，不寫 state）。

    回傳 ``(候選段數, Segment.index → 註記, Segment.index → 生成成功的 kind 集合)``。
    成功集合是 P0 修復的核心：只有「該段該 kind 這批真的生成成功」才允許替換舊註記，
    LLM 失敗／JSON 壞形不得清空已付費產物。
    """
    generated: dict[int, list[EditorNote]] = {}
    succeeded: dict[int, set[str]] = {}
    negative: dict[int, set[str]] = {}
    candidates = 0
    # hash 快取（2026-11-01 主上定案）：只有「輸入文字或契約簽章變了」的 (段, kind)
    # 才進偵測與生成；其餘 0 呼叫。review-apply／polish 改譯文後自然失效。
    stale: dict[str, set[int]] = {
        preset.kind: {seg.index for seg in targets if not note_is_fresh(seg, preset)}
        for preset in presets
    }
    active = [
        seg for seg in targets if any(seg.index in stale[p.kind] for p in presets)
    ]
    for batch in _pack_batches(active, budget):
        found, detect_ok = agent.detect_batch(batch, enabled_kinds, context=context)
        if not detect_ok:
            continue  # 偵測不可信：不寫負向快取、不生成
        for seg in batch:
            proposed = set(found.get(batch.index(seg), []))
            skip = {p.kind for p in presets if p.kind not in proposed}
            if skip:
                negative.setdefault(seg.index, set()).update(skip)
        if not found:
            continue
        candidates += len(found)
        for preset in presets:
            picked = [
                batch[pos]
                for pos, kinds in sorted(found.items())
                if preset.kind in kinds and batch[pos].index in stale[preset.kind]
            ]
            if not picked:
                continue
            result = agent.generate_batch(picked, preset, context=context)
            if not result.ok:
                # 本批不可信：不動這些段的舊註記（唯一的資料保護點）。
                continue
            for seg in picked:
                succeeded.setdefault(seg.index, set()).add(preset.kind)
            for pos, notes in result.notes_by_position.items():
                generated.setdefault(picked[pos].index, []).extend(notes)
    return candidates, generated, succeeded, negative


def _chapter_indices(store: RunStore, chapters: int | Sequence[int] | None) -> list[int]:
    """解析本次要處理的章號：None=全書（manifest 章序），int=單章，序列=指定章集。"""
    if chapters is None:
        manifest = store.load_manifest()
        return [
            item["index"]
            for item in manifest.get("chapters", [])
            if isinstance(item.get("index"), int)
        ]
    if isinstance(chapters, int) and not isinstance(chapters, bool):
        return [chapters]
    return [ci for ci in chapters if isinstance(ci, int) and not isinstance(ci, bool)]


def _enabled_presets(enabled_kinds: frozenset[str]) -> list[EditorNotePreset]:
    """依 registry 順序取本輪啟用的 preset（preset:kind 1:1，順序穩定可重現）。"""
    return [preset for preset in EDITOR_NOTE_PRESETS.values() if preset.kind in enabled_kinds]


def _pronoun_brief(characters: Sequence[dict[str, Any]]) -> str:
    """從角色 pragmatics.deixis 抽出「自稱「X」」，渲染成注入用的自稱基線行。

    只取**有明寫自稱**的角色（舊書／缺 pragmatics 時回空字串）；格式固定
    ``  - 菜実：自稱「あたし」``，供生成端決定註記的第一人稱（中文形全書統一）。
    """
    lines: list[str] = []
    for character in characters:
        if not isinstance(character, dict):
            continue
        pragmatics = character.get("pragmatics")
        if not isinstance(pragmatics, dict):
            continue
        deixis = pragmatics.get("deixis")
        if not isinstance(deixis, str):
            continue
        match = re.search("自稱「([^」]+)」", deixis)
        if not match:
            continue
        name = character.get("target") or character.get("source") or ""
        if not name:
            continue
        lines.append(f"  - {name}：自稱「{match.group(1)}」")
    return "\n".join(lines)


def _iter_waves(indices: Sequence[int], size: int) -> Iterator[list[int]]:
    """把章號按 wave 大小切片（size=1 即逐章）。"""
    for start in range(0, len(indices), size):
        yield list(indices[start : start + size])


def _chapter_context(
    runtime: PipelineRuntime, store: RunStore, ci: int, chapter: Chapter
) -> EditorNoteContext:
    """組建一章的進度感知上下文（唯讀，worker 內呼叫；10-29 r18-note-roles-split）。

    三個來源都可缺席（舊書／無角色索引的書渲染為空）：
    * digest：``meta["source_digest"]``（情節梗概，analyzer 統掃產出）；
    * state：``meta["source_state"]``（章節狀態：關係/性進度＋衣著道具，獨立預算）；
    * char_brief：章級角色索引 → ``analyzer.style_brief(include_note=False)``
      （與 ``translation.py`` 的章級 style 同機制）；角色挑選的 log_event 用 no-op——
      事件只由主線程發（=1 byte-identical 契約）；
    * chapter_source：章內上下文＝本章 text 段原文節錄（≤NOTE_CONTEXT_WINDOW 字防禦性上限，
      供生成端判斷「偷看原文進度」與「剛剛好」落點）。
    """
    digest = str(chapter.meta.get("source_digest") or "")
    raw_state = chapter.meta.get("source_state")
    # state＝「角色 → 狀態」字典（每角色各自 ≤400 字）；渲染成逐角色行。
    state = "\n".join(
        f"{name}：{value}" if name else value
        for name, value in (raw_state or {}).items()
    ) if isinstance(raw_state, dict) else str(raw_state or "")
    analysis = store.load_analysis() or {}
    characters = analysis.get("characters") if isinstance(analysis, dict) else None
    ch_index, _ = select_chapter_characters(
        lambda *args, **kwargs: None, ci, characters, chapter.text_segments
    )
    char_brief = ""
    if ch_index:
        char_brief = runtime.analyzer.style_brief(
            {**analysis, "characters": ch_index},
            include_note=False,
        )
        # 自稱基線（10-31 重生成實測：譯文全書用「我」，註記卻出現 133 次「人家」）。
        # 角色基線的 pragmatics.deixis 已寫明原文自稱（菜実＝あたし），把它注入給
        # 生成端，讓註記的自稱「由角色基線決定」而不是模型自由漂移。
        pronouns = _pronoun_brief(ch_index)
        if pronouns:
            char_brief = f"{char_brief}\n自稱基線：\n{pronouns}"
    chapter_source = "\n".join(seg.source for seg in chapter.text_segments)[
        : NOTE_CONTEXT_WINDOW
    ]
    # tgt-only preset 的章內上下文（2026-11-01）：只給譯文節錄，否則又從原文借詞。
    chapter_target = "\n".join(seg.target or "" for seg in chapter.text_segments)[
        : NOTE_CONTEXT_WINDOW
    ]
    # 世界設定（book scope）：公開全裸社會、感染式群交常態這類世界觀只存在
    # analysis.book_synopsis，不在章原文——不注入就只能靠模型猜（實測 ch8 的
    # 規範落差因此寫成「周圍環境的催化」）。style_brief 不動，另走 world_brief。
    world = runtime.analyzer.world_brief(analysis) if isinstance(analysis, dict) else ""
    return EditorNoteContext(
        digest=digest,
        state=state,
        char_brief=char_brief,
        chapter_source=chapter_source,
        chapter_target=chapter_target,
        world=world,
    )


def _collect_for_chapter(
    runtime: PipelineRuntime,
    agent: EditorNoteAgent,
    store: RunStore,
    ci: int,
    presets: Sequence[EditorNotePreset],
    enabled_kinds: frozenset[str],
    budget: int,
) -> ChapterNotes:
    """worker：讀一章（唯讀）＋跑偵測/生成，回傳工作結果；不寫 state、不發事件。

    壞章/缺章以 ``error`` 回傳，由主線程統一記帳與發事件（事件序穩定）。
    """
    try:
        chapter = store.load_chapter(ci)
    except (OSError, ValueError) as error:
        return ChapterNotes(ci, error=type(error).__name__)
    targets = _note_segments(chapter)
    context = _chapter_context(runtime, store, ci, chapter)
    candidates, generated, succeeded, negative = _collect_chapter(
        agent, targets, presets, enabled_kinds, budget, context=context
    )
    return ChapterNotes(
        ci,
        segments=len(targets),
        candidates=candidates,
        generated=generated,
        succeeded=succeeded,
        error=None,
        negative=negative,
    )


def _apply_chapter_work(
    store: RunStore,
    work: ChapterNotes,
    enabled_kinds: frozenset[str],
) -> tuple[int, int, bool]:
    """主線程落盤：重讀章 → `_apply_notes` → 有變更才寫回（依章序呼叫）。"""
    chapter = store.load_chapter(work.chapter)
    written, replaced, changed = _apply_notes(
        chapter, work.generated, enabled_kinds, work.succeeded
    )
    # 指紋落盤（與註記同一次 save）：只記「本輪真的生成成功」的 kind，
    # 失敗的 kind 不更新 → 下次仍會重試。
    by_kind = {preset.kind: preset for preset in EDITOR_NOTE_PRESETS.values()}
    for seg in chapter.segments:
        kinds = set(work.succeeded.get(seg.index) or ()) | set(
            work.negative.get(seg.index) or ()
        )
        if not kinds:
            continue
        hashes = dict(seg.meta.get("editor_notes_hashes") or {})
        for kind in kinds:
            preset = by_kind.get(kind)
            if preset is not None:
                hashes[kind] = note_fingerprint(seg, preset)
        if hashes:
            seg.meta["editor_notes_hashes"] = hashes
            changed = True
    if changed:
        store.save_chapter(chapter)
    return written, replaced, changed


def run_editor_notes(
    runtime: PipelineRuntime,
    store: RunStore,
    *,
    chapters: int | Sequence[int] | None = None,
    progress: ProgressFn | None = None,
    clear: bool = False,
    assume_yes: bool = False,
) -> dict[str, Any]:
    """為指定章（預設全書）產生編者註記並落盤，回傳逐章與總計摘要。

    流程（逐章）：偵測批（cheap）挑候選段 → 依 kind 分組送生成批（strong）→
    三閘校驗 → 寫回 ``Segment.meta["editor_notes"]`` → 章末 ``store.save_chapter``。
    總閘關閉時回 ``{"enabled": False, ...}`` 且零 LLM 呼叫。

    ``clear``（10-29-editor-notes-clear）：跑前先移除範圍內**啟用 kind** 的既有註記
    （偵測決定論性下，舊註記唯一的 revisit 路徑）。``clear=True`` 且未帶
    ``assume_yes`` 時為**預覽**：只統計將清除的註記數（含 legacy 付費註記，同 kind
    無法機械辨識），零 LLM、零狀態變更，摘要帶 ``clear_preview`` 且 ``ran=False``。
    ``clear=True`` 且 ``assume_yes=True``：逐章清除（主線程、``editor_notes_cleared``
    事件帶計數）後照常生成。**先清後跑＝明示資料損失**：清除後生成失敗不自動回復
    （P0 只保護非 clear 路徑）。
    """
    config = runtime.config
    enabled_kinds = config.enabled_editor_note_kinds()
    summary: dict[str, Any] = {
        "enabled": bool(enabled_kinds),
        "kinds": sorted(enabled_kinds),
        "chapters": [],
        "segments_scanned": 0,
        "candidates": 0,
        "notes_written": 0,
        "notes_replaced": 0,
        "chapters_failed": 0,
    }
    if not enabled_kinds:
        return summary

    indices = _chapter_indices(store, chapters)
    presets = _enabled_presets(enabled_kinds)
    agent: EditorNoteAgent = runtime.editor_note_agent
    budget = config.segment.max_chars_per_batch
    summary["notes_cleared"] = 0
    if clear:
        by_kind: dict[str, int] = {}
        cleared_total = 0
        preserved_total = 0
        unreadable = 0
        for ci in indices:
            try:
                chapter = store.load_chapter(ci)
            except (OSError, ValueError):
                unreadable += 1
                continue
            if assume_yes:
                counts = clear_chapter_notes(chapter, enabled_kinds)
                if counts:
                    store.save_chapter(chapter)
            else:
                counts = count_chapter_notes(chapter, only_kinds=enabled_kinds)
                all_counts = count_chapter_notes(chapter)
                preserved_total += sum(all_counts.values()) - sum(counts.values())
            for kind, count in counts.items():
                by_kind[kind] = by_kind.get(kind, 0) + count
                cleared_total += count
        if not assume_yes:
            # 預覽閘（數量提示）：零 LLM、零狀態變更，提示補 --yes。
            runtime.log_event(
                store,
                "editor_notes_clear_preview",
                chapter_count=len(indices),
                total=cleared_total,
                by_kind=by_kind,
            )
            summary["clear_preview"] = {
                "total": cleared_total,
                "by_kind": by_kind,
                "chapters": len(indices),
                "preserved": preserved_total,
            }
            summary["ran"] = False
            return summary
        summary["notes_cleared"] = cleared_total
        runtime.log_event(
            store,
            "editor_notes_cleared",
            chapter_count=len(indices),
            total=cleared_total,
            by_kind=by_kind,
            chapters_unreadable=unreadable,
        )
    runtime.log_event(
        store,
        "editor_notes_started",
        kinds=summary["kinds"],
        chapters=indices,
    )
    total = len(indices)
    concurrency = max(1, config.pipeline.editor_notes_concurrency)
    done = 0
    # wave 內 LLM 並行、主線程依章序落盤（比照 chapter-bible-reconcile §10）；
    # concurrency=1 退化為逐章序列，產物與事件序與舊實作一致。
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        for wave in _iter_waves(indices, concurrency):
            if concurrency == 1:
                works = [
                    _collect_for_chapter(
                        runtime, agent, store, ci, presets, enabled_kinds, budget
                    )
                    for ci in wave
                ]
            else:
                futures = [
                    pool.submit(
                        _collect_for_chapter,
                        runtime,
                        agent,
                        store,
                        ci,
                        presets,
                        enabled_kinds,
                        budget,
                    )
                    for ci in wave
                ]
                works = [future.result() for future in futures]
            for work in works:
                if work.error:
                    # 缺章/壞章不該讓整個註記階段中止（多數章仍可用）。
                    summary["chapters_failed"] += 1
                    runtime.log_event(
                        store,
                        "editor_notes_chapter_skipped",
                        chapter=work.chapter,
                        error=work.error,
                    )
                    continue
                summary["segments_scanned"] += work.segments
                written, replaced, changed = _apply_chapter_work(store, work, enabled_kinds)
                summary["candidates"] += work.candidates
                summary["notes_written"] += written
                summary["notes_replaced"] += replaced
                summary["chapters"].append(
                    {
                        "chapter": work.chapter,
                        "segments": work.segments,
                        "candidates": work.candidates,
                        "notes_written": written,
                        "notes_replaced": replaced,
                        "saved": changed,
                    }
                )
                done += 1
                if progress:
                    progress(done, total, f"編者註記：第 {work.chapter} 章完成")

    if progress and total:
        progress(total, total, "編者註記完成")
    runtime.log_event(
        store,
        "editor_notes_finished",
        kinds=summary["kinds"],
        chapter_count=len(summary["chapters"]),
        segments_scanned=summary["segments_scanned"],
        notes_written=summary["notes_written"],
        notes_replaced=summary["notes_replaced"],
        chapters_failed=summary["chapters_failed"],
    )
    return summary


class EditorNotesService:
    """編者註記層領域服務：持有共享 runtime，封裝總閘判定與階段計時。

    主流程 hook 與 `editor-notes` 指令都經此入口（禁止在 orchestrator 內重寫
    閘門或分批邏輯，維持薄協調器契約）。
    """

    def __init__(self, runtime: PipelineRuntime):
        """保存共享 runtime（LLM client / config / agent 單一來源）。"""
        self._runtime = runtime

    def run(
        self,
        store: RunStore,
        *,
        chapters: int | Sequence[int] | None = None,
        progress: ProgressFn | None = None,
        clear: bool = False,
        assume_yes: bool = False,
    ) -> dict[str, Any]:
        """跑編者註記遍並回摘要；總閘關閉時回 ``enabled=False`` 且零 LLM。

        ``clear`` / ``assume_yes`` 僅 `editor-notes` 指令使用（主流程 hook 預設
        False，行為不變）；語義見 :func:`run_editor_notes`。
        """
        return run_editor_notes(
            self._runtime,
            store,
            chapters=chapters,
            progress=progress,
            clear=clear,
            assume_yes=assume_yes,
        )

    def run_if_enabled(
        self,
        store: RunStore,
        *,
        chapters: int | Sequence[int] | None = None,
        progress: ProgressFn | None = None,
    ) -> dict[str, Any] | None:
        """主流程 hook 專用：總閘關閉（或 preset 全關）即回 None、零 LLM 呼叫。

        `Config.enabled_editor_note_kinds()` 是唯一閘門（PRD 驗收 1）；勿在
        orchestrator 或 CLI 另立判斷。
        """
        if not self._runtime.config.enabled_editor_note_kinds():
            return None
        return self._runtime.measure_stage_call(
            "editor_notes",
            run_editor_notes,
            self._runtime,
            store,
            chapters=chapters,
            progress=progress,
        )
