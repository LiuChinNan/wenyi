"""編者註記產生流程（editor notes run）：偵測 → 生成 → 三閘 → 寫 `Segment.meta`。

單一 SSOT：`trans-novel editor-notes` 指令與 orchestrator 的 review 後 hook 都只呼叫
:func:`run_editor_notes`，禁止兩套實現。

契約（10-28-editor-notes-layer）：
  * **不動正文**：本模組只寫 `meta["editor_notes"]`，`target`/`source`/`polished`
    一律不碰（譯文契約與潤色等長契約零接觸）。
  * **幂等替換**：本輪啟用 kind 的既有註記整批換新，未啟用 kind 的既有註記原樣保留
    （關掉 preset 不清除既有資料，渲染端負責過濾）。
  * **零 LLM 短路**：`Config.enabled_editor_note_kinds()` 為空（總閘關閉或分閘全關）
    → 直接回 summary，不讀章、不呼叫模型。
  * **失敗不中斷管線**：LLM 失敗由 Agent 契約回退空結果並記事件；該章沒有新註記時
    只是維持原狀，管線繼續下一章。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ..agents.editor_notes import (
    EDITOR_NOTE_PRESETS,
    MAX_SEGS_PER_BATCH,
    EditorNote,
    EditorNoteAgent,
    EditorNotePreset,
)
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


def _apply_notes(
    chapter: Chapter,
    generated: dict[int, list[EditorNote]],
    enabled_kinds: frozenset[str],
    refreshed: set[int],
) -> tuple[int, int, bool]:
    """把本輪註記寫回章內各段 meta，回傳 ``(寫入數, 替換掉數, 是否有變更)``。

    ``refreshed`` 是本輪**實際被偵測為候選**的段號集合，決定幂等替換的範圍：

    * 候選段：``kind`` 在啟用集內的既有註記視為本輪舊產物 → 換新（計入替換數），
      沒生成新註記就等於「模型判定不需要」，舊註記移除；
    * 非候選段（含偵測失敗/未送出的段）：既有註記**原樣保留**——這是失敗不損資料的
      關鍵，否則 provider 掛掉一次就會把整章既有註記清空。

    清空後不留空 list（`pop` 掉鍵，狀態整潔）。
    """
    written = 0
    replaced = 0
    changed = False
    for seg in chapter.segments:
        old_raw = seg.meta.get("editor_notes")
        old = old_raw if isinstance(old_raw, list) else []
        kept: list[dict[str, Any]] = []
        for item in old:
            if not isinstance(item, dict):
                continue
            kind = item.get("kind")
            if seg.index in refreshed and isinstance(kind, str) and kind in enabled_kinds:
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


def run_editor_notes(
    runtime: PipelineRuntime,
    store: RunStore,
    *,
    chapters: int | Sequence[int] | None = None,
    progress: ProgressFn | None = None,
) -> dict[str, Any]:
    """為指定章（預設全書）產生編者註記並落盤，回傳逐章與總計摘要。

    流程（逐章）：偵測批（cheap）挑候選段 → 依 kind 分組送生成批（strong）→
    三閘校驗 → 寫回 ``Segment.meta["editor_notes"]`` → 章末 ``store.save_chapter``。
    總閘關閉時回 ``{"enabled": False, ...}`` 且零 LLM 呼叫。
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
    runtime.log_event(
        store,
        "editor_notes_started",
        kinds=summary["kinds"],
        chapters=indices,
    )
    total = len(indices)
    for done, ci in enumerate(indices, start=1):
        if progress:
            progress(done - 1, total, f"編者註記：第 {ci} 章")
        try:
            chapter = store.load_chapter(ci)
        except (OSError, ValueError) as error:
            # 缺章/壞章不該讓整個註記階段中止（多數章仍可用）。
            summary["chapters_failed"] += 1
            runtime.log_event(
                store,
                "editor_notes_chapter_skipped",
                chapter=ci,
                error=type(error).__name__,
                detail=str(error)[:200],
            )
            continue

        targets = _note_segments(chapter)
        summary["segments_scanned"] += len(targets)
        generated: dict[int, list[EditorNote]] = {}
        refreshed: set[int] = set()
        candidates = 0
        for batch in _pack_batches(targets, budget):
            found = agent.detect(batch, enabled_kinds)
            if not found:
                continue
            candidates += len(found)
            refreshed |= {batch[pos].index for pos in found}
            for preset in presets:
                picked = [
                    batch[pos] for pos, kinds in sorted(found.items()) if preset.kind in kinds
                ]
                if not picked:
                    continue
                produced = agent.generate_batch(picked, preset)
                for pos, notes in produced.items():
                    generated.setdefault(picked[pos].index, []).extend(notes)

        written, replaced, changed = _apply_notes(chapter, generated, enabled_kinds, refreshed)
        if changed:
            store.save_chapter(chapter)
        summary["candidates"] += candidates
        summary["notes_written"] += written
        summary["notes_replaced"] += replaced
        summary["chapters"].append(
            {
                "chapter": ci,
                "segments": len(targets),
                "candidates": candidates,
                "notes_written": written,
                "notes_replaced": replaced,
                "saved": changed,
            }
        )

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
    ) -> dict[str, Any]:
        """跑編者註記遍並回摘要；總閘關閉時回 ``enabled=False`` 且零 LLM。"""
        return run_editor_notes(
            self._runtime,
            store,
            chapters=chapters,
            progress=progress,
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
