// 说话人审校 Web UI 主入口：左側 toolbar（書名 + 對話/術語兩分支）+ 對話審查面板 + 術語審查面板。
import { useEffect, useState } from "react";
import { buildBatchConfirmOps, useSpeechReview } from "./hooks/useSpeechReview";
import { useGlossaryReview } from "./hooks/useGlossaryReview";
import type { Character, DirtyOp, Segment } from "./types";
import { CharacterInspector } from "./components/CharacterInspector";
import { FilterBar } from "./components/FilterBar";
import { GlossaryGrid } from "./components/GlossaryGrid";
import { GrepScroller } from "./components/GrepScroller";
import { RefineChat } from "./components/RefineChat";
import { SaveBar } from "./components/SaveBar";
import { SegmentFeed } from "./components/SegmentFeed";

type Route = "dialog" | "glossary";

// 由 hash 解析路由：#/glossary → glossary，其餘（含空/未知 hash）→ dialog。
function routeFromHash(): Route {
  const h = window.location.hash.replace(/^#\/?/, "");
  return h === "glossary" ? "glossary" : "dialog";
}

export function App() {
  const r = useSpeechReview();
  const g = useGlossaryReview();
  const [route, setRoute] = useState<Route>("dialog");
  // 術語面板本地狀態：grid 選中術語（驅動 grep scroller）
  const [selectedTerm, setSelectedTerm] = useState<string | null>(null);
  const [previewChar, setPreviewChar] = useState<string | null>(null);
  const [previewActive, setPreviewActive] = useState(false);
  const [focusedIndex, setFocusedIndex] = useState<number | null>(null);

  const roster: Character[] = r.chapter?.roster ?? [];
  const segments = r.chapter?.chapter.segments ?? [];

  // hash 單向同步：mount 時由 hash 決定初始路由；hashchange（back/forward/共享連結）
  // 走同一守衛（F5）：dirty（對話或術語）非空時先確認，取消 → revert hash 到當前路由，不切換。
  useEffect(() => {
    const sync = () => {
      const next = routeFromHash();
      if (next === route) return;
      const hasDirty = r.dirty.length > 0 || g.dirty.length > 0;
      if (hasDirty && !window.confirm("有未保存改动，切换面板将丢弃这些改动。确定切换？")) {
        // 取消：revert hash 到当前路由，不切换
        window.location.hash = route === "glossary" ? "/glossary" : "/dialog";
        return;
      }
      setRoute(next);
    };
    sync();
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, [route, r.dirty, g.dirty]);

  // 切面板守衛（F5）：r.dirty 或 g.dirty 非空時先確認（丟棄草稿才切換），防舊面板髒操作被帶到新面板。
  function handleRouteChange(next: Route) {
    if (next === route) return;
    const hasDirty = r.dirty.length > 0 || g.dirty.length > 0;
    if (hasDirty && !window.confirm("有未保存改动，切换面板将丢弃这些改动。确定切换？")) {
      // 取消：revert hash 到当前路由，不切换
      window.location.hash = route === "glossary" ? "/glossary" : "/dialog";
      return;
    }
    setRoute(next);
    window.location.hash = next === "glossary" ? "/glossary" : "/dialog";
  }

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

  // 分支按鈕樣式：active 高亮 accent-soft 底 + accent 字，idle 灰字 hover。
  const activeBtn = "rounded bg-accent-soft px-3 py-1.5 text-sm font-medium text-accent";
  const idleBtn = "rounded px-3 py-1.5 text-sm text-ink/60 hover:bg-ink/5";

  return (
    <div className="flex min-h-screen">
      {/* 左側 Toolbar：書名 + 對話/術語兩分支按鈕（對標 vendor SidebarItem active 形） */}
      <aside className="w-56 shrink-0 border-r border-ink/15 bg-white p-3" data-testid="toolbar">
        <div className="mb-3 text-lg font-semibold" data-testid="book-title">
          {r.bookTitle || "说话人审校"}
        </div>
        <nav className="space-y-1">
          <button
            type="button"
            onClick={() => handleRouteChange("dialog")}
            className={route === "dialog" ? activeBtn : idleBtn}
            data-testid="route-dialog"
          >
            對話審查
          </button>
          <button
            type="button"
            onClick={() => handleRouteChange("glossary")}
            className={route === "glossary" ? activeBtn : idleBtn}
            data-testid="route-glossary"
          >
            術語審查
          </button>
        </nav>
      </aside>

      <main className="flex-1">
        {route === "dialog" ? (
          <>
            {/* 既有對話審查布局：header（章節 select + 批量確認）+ FilterBar + SegmentFeed|CharacterInspector + SaveBar */}
            <header className="border-b border-ink/15 bg-white px-4 py-3">
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-1 text-sm">
                  章節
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
                      批量確認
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
                          // 聚焦聯動 inspector（聚焦對話段時顯示其說話人）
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
          </>
        ) : (
          <div className="space-y-3 p-4" data-testid="glossary-panel">
            {/* 術語列表（grid，刀6）：book-scoped 可編輯 grid + 保存欄 */}
            <GlossaryGrid
              terms={g.terms}
              filters={g.filters}
              setFilter={g.setFilter}
              dirty={g.dirty}
              addDirty={g.addDirty}
              undoDirty={g.undoDirty}
              undoAll={g.undoAll}
              saveAll={g.saveAll}
              saving={g.saving}
              stale={g.stale}
              onSelectTerm={setSelectedTerm}
            />
            {/* 選集鋪設（scroller，刀7）：按選中術語拉取 grep 命中位點，多選經 nlp-fix-apply 回放 */}
            {(() => {
              const d = selectedTerm ? g.dirty.find((x) => x.term === selectedTerm) : undefined;
              const row = selectedTerm ? g.terms.find((t) => t.source === selectedTerm) : undefined;
              const editedFields = {
                target: d?.target ?? row?.target,
                type: d?.type ?? row?.type,
                subtype: d?.subtype ?? row?.type_secondary,
                gender: d?.gender ?? row?.gender,
                extra: d?.extra ?? "",
                alias_to: d?.alias_to,
                // F1：当前术语的 keep 标记（列表数据），避免 nlp-fix-apply 重置 keep
                keep: row?.keep,
              };
              return (
                <GrepScroller
                  term={selectedTerm}
                  revision={g.glossaryRevision}
                  editedFields={editedFields}
                  onApplied={() => {
                    // nlp-fix-apply 应用后重拉术语列表，同步新 revision
                    g.refresh();
                  }}
                />
              );
            })()}
            {/* 術語研議（chat，刀8）：LLM 深度研究 + 人工確認落庫 + 衝突只讀列表 */}
            <RefineChat
              term={selectedTerm}
              revision={g.glossaryRevision}
              onApplied={() => {
                // refine/apply 应用后重拉术语列表，同步新 revision
                g.refresh();
              }}
            />
          </div>
        )}
      </main>
    </div>
  );
}
