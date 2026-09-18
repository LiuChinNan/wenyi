// 说话人审校 Web UI 主入口：章节选择 + 筛选 + 正文阅读流 + 角色侧栏 + 保存栏。
import { useState } from "react";
import { buildBatchConfirmOps, useSpeechReview } from "./hooks/useSpeechReview";
import type { Character, DirtyOp, Segment } from "./types";
import { CharacterInspector } from "./components/CharacterInspector";
import { FilterBar } from "./components/FilterBar";
import { SaveBar } from "./components/SaveBar";
import { SegmentFeed } from "./components/SegmentFeed";

export function App() {
  const r = useSpeechReview();
  const [previewChar, setPreviewChar] = useState<string | null>(null);
  const [previewActive, setPreviewActive] = useState(false);
  const [focusedIndex, setFocusedIndex] = useState<number | null>(null);

  const roster: Character[] = r.chapter?.roster ?? [];
  const segments = r.chapter?.chapter.segments ?? [];

  // 预览（移动候选）→ 联动 inspector，不产生 dirty
  function handlePreview(source: string | null) {
    setPreviewChar(source);
    setPreviewActive(source != null);
  }

  // 段查找：按 index 值定位（禁用数组位置——段序列可能含空段偏移）。
  function segByIndex(idx: number): Segment | undefined {
    return segments.find((s) => s.index === idx);
  }

  // 确认指派 → 生成 assign 脏操作
  function handleAssign(segIndex: number, source: string) {
    const seg = segByIndex(segIndex);
    const prev = seg?.meta ? { ...seg.meta } : {};
    r.addDirty({ segment_index: segIndex, action: "assign", speaker: source, prev });
    setPreviewChar(source);
    setPreviewActive(false);
  }

  // 标为旁白 → 生成 narration 脏操作
  function handleNarration(segIndex: number) {
    const seg = segByIndex(segIndex);
    const prev = seg?.meta ? { ...seg.meta } : {};
    r.addDirty({ segment_index: segIndex, action: "narration", prev });
  }

  // 确认预测说话人（V 按钮）→ 生成 confirm 脏操作
  function handleConfirm(segIndex: number) {
    const seg = segByIndex(segIndex);
    const prev = seg?.meta ? { ...seg.meta } : {};
    r.addDirty({ segment_index: segIndex, action: "confirm", prev });
  }

  // 批量确认：高置信 + 非空说话人 → 本地 confirm 操作（进 dirty）
  function handleBatchConfirm() {
    const ops = buildBatchConfirmOps(segments);
    for (const op of ops) {
      const seg = segments.find((s) => s.index === op.segment_index);
      const prev = seg?.meta ? { ...seg.meta } : {};
      r.addDirty({ segment_index: op.segment_index, action: "confirm", prev });
    }
  }

  // 切章守卫：dirty 非空时先确认（丢弃草稿才切换），防止旧章脏操作被提交到新章。
  function handleChapterChange(idx: number) {
    if (r.dirty.length > 0 && !window.confirm("有未保存改动，切换章节将丢弃这些改动。确定切换？")) {
      return;
    }
    r.selectChapter(idx);
  }

  const inspectorChar: Character | null =
    (previewChar ? roster.find((c) => c.source === previewChar) ?? null : null) ??
    (r.inspectorChar ? roster.find((c) => c.source === r.inspectorChar) ?? null : null);

  return (
    <div className="min-h-screen">
      {/* 顶部工具栏 */}
      <header className="border-b border-ink/15 bg-white px-4 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-lg font-semibold" data-testid="book-title">
            {r.bookTitle || "说话人审校"}
          </h1>
          <label className="flex items-center gap-1 text-sm">
            章节
            <select
              value={r.selected ?? ""}
              onChange={(e) => handleChapterChange(Number(e.target.value))}
              className="rounded border border-ink/20 px-2 py-1"
              data-testid="chapter-select"
            >
              {r.chapters.map((c) => (
                <option key={c.index} value={c.index}>
                  {c.title} (待审 {c.unconfirmed_count ?? 0})
                </option>
              ))}
            </select>
          </label>
          {segments.length > 0 && (
            <button
              type="button"
              onClick={handleBatchConfirm}
              className="rounded border border-accent px-3 py-1 text-sm text-accent"
              data-testid="batch-confirm"
            >
              批量确认
            </button>
          )}
        </div>
      </header>

      {r.error && (
        <div className="mx-4 mt-3 rounded bg-red-100 px-3 py-2 text-sm text-red-700" data-testid="app-error">
          {r.error}
        </div>
      )}

      <div className="p-4">
        {r.chapter && (
          <div className="space-y-3">
            <FilterBar
              filters={r.filters}
              setFilter={r.setFilter}
              setFilters={r.setFilters}
              roster={roster}
            />
            <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
              <div className="max-h-[calc(100vh-12rem)] overflow-y-auto rounded border border-ink/10" data-testid="segment-scroll-panel">
                <SegmentFeed
                  segments={segments}
                  roster={roster}
                  filters={r.filters}
                  dirty={r.dirty}
                  focusedIndex={focusedIndex}
                  onPreview={handlePreview}
                  onAssign={handleAssign}
                  onMarkNarration={handleNarration}
                  onConfirm={handleConfirm}
                  onFocus={(i) => {
                    setFocusedIndex(i);
                    // 聚焦联动 inspector（聚焦对话段时显示其说话人）
                    if (i != null) {
                      const seg = segments.find((s) => s.index === i);
                      if (seg && typeof seg.meta?.speaker === "string") {
                        r.setInspectorChar(seg.meta.speaker);
                      }
                    }
                  }}
                />
              </div>
              <div className="space-y-3">
                <CharacterInspector character={inspectorChar} preview={previewActive} />
              </div>
            </div>
          </div>
        )}
      </div>

      {r.chapter && (
        <SaveBar
          dirty={r.dirty}
          saving={r.saving}
          stale={r.stale}
          onUndoAll={r.undoAll}
          onUndoOne={r.undoDirty}
          onSaveAll={r.saveAll}
          roster={roster}
        />
      )}
    </div>
  );
}
