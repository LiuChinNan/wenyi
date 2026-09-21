// 说话人审校 Web UI 主入口：左側 toolbar（書名 + 對話/術語兩分支）+ 對話審查面板 + 術語審查面板。
import { useEffect, useMemo, useState } from "react";
import { bulkHits, buildBatchConfirmOps, useSpeechReview } from "./hooks/useSpeechReview";
import { useGlossaryReview } from "./hooks/useGlossaryReview";
import type { Character, DirtyOp, Segment } from "./types";
import { BulkAssignBar } from "./components/BulkAssignBar";
import { CharacterInspector } from "./components/CharacterInspector";
import { FilterBar } from "./components/FilterBar";
import { SaveBar } from "./components/SaveBar";
import { SegmentFeed, effectiveSpeaker } from "./components/SegmentFeed";
import { TermActionPanel } from "./components/TermActionPanel";
import { TermFocus } from "./components/TermFocus";
import { TermToolbar } from "./components/TermToolbar";

type Route = "dialog" | "glossary";

// 由 hash 解析路由：#/glossary → glossary，其餘（含空/未知 hash）→ dialog。
function routeFromHash(): Route {
  const h = window.location.hash.replace(/^#\/?/, "");
  return h === "glossary" ? "glossary" : "dialog";
}

// 斷點偵測（單一 Inspector 實例的渲染位置切換）：≥1024 桌面雙列，<1024 抽屉。
// 用 JS matchMedia 而非純 CSS 隱藏，是為了保證 DOM 中任何時刻只有一個 CharacterInspector。
function useIsDesktop(): boolean {
  const [isDesktop, setIsDesktop] = useState(() => {
    // jsdom 無 matchMedia → 視為非桌面（測試走抽屉路徑）；真實瀏覽器正常偵測。
    if (typeof window.matchMedia !== "function") return false;
    return window.matchMedia("(min-width: 1024px)").matches;
  });
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(min-width: 1024px)");
    const onChange = (e: MediaQueryListEvent) => setIsDesktop(e.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);
  return isDesktop;
}

export function App() {
  const r = useSpeechReview();
  const g = useGlossaryReview();
  const [route, setRoute] = useState<Route>("dialog");
  // 术语面板本地状态：聚焦词驱动主卡、选集与研议。
  const [selectedTerm, setSelectedTerm] = useState<string | null>(null);
  const [previewChar, setPreviewChar] = useState<string | null>(null);
  const [previewActive, setPreviewActive] = useState(false);
  const [focusedIndex, setFocusedIndex] = useState<number | null>(null);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const isDesktop = useIsDesktop();
  // 批量 TERM 指派状态（前端易失，不写 state 文件）
  const [bulkTerm, setBulkTerm] = useState("");
  const [bulkSelected, setBulkSelected] = useState<Set<number>>(new Set());
  const [bulkShowFull, setBulkShowFull] = useState(false);
  const [bulkTargetSpeaker, setBulkTargetSpeaker] = useState<string | null>(null);
  // R8：跳过已确认（默认不勾；TERM 切换保留偏好，切章清空）
  const [bulkSkipConfirmed, setBulkSkipConfirmed] = useState(false);
  // R9：跳过已指派（默认不勾；TERM 切换保留偏好，切章清空）
  const [bulkSkipAssigned, setBulkSkipAssigned] = useState(false);

  const roster: Character[] = r.chapter?.roster ?? [];
  const segments = r.chapter?.chapter.segments ?? [];
  // status/search 已由 hook 请求后过滤；verdict 仍是本地过滤。
  const visibleGlossaryTerms = useMemo(
    () => g.terms.filter((term) => !g.filters.verdict || term.verdict === g.filters.verdict),
    [g.filters.verdict, g.terms],
  );
  const selectedGlossaryIndex = Math.max(
    0,
    visibleGlossaryTerms.findIndex((term) => term.source === selectedTerm),
  );
  const selectedGlossaryRow = selectedTerm
    ? g.terms.find((term) => term.source === selectedTerm)
    : undefined;
  const selectedGlossaryDirty = selectedTerm
    ? g.dirty.find((operation) => operation.term === selectedTerm)
    : undefined;
  const selectedGlossaryFields = {
    target: selectedGlossaryDirty?.target ?? selectedGlossaryRow?.target,
    type: selectedGlossaryDirty?.type ?? selectedGlossaryRow?.type,
    subtype: selectedGlossaryDirty?.subtype ?? selectedGlossaryRow?.type_secondary,
    gender: selectedGlossaryDirty?.gender ?? selectedGlossaryRow?.gender,
    extra: selectedGlossaryDirty?.extra ?? "",
    alias_to: selectedGlossaryDirty?.alias_to,
    canonical: selectedGlossaryDirty?.canonical,
    // 当前术语 keep 标记不能被 nlp-fix-apply 重置。
    keep: selectedGlossaryRow?.keep,
  };
  const selectGlossaryAt = (index: number) => {
    const term = visibleGlossaryTerms[index];
    if (term) setSelectedTerm(term.source);
  };
  const jumpToDirtyGlossaryTerm = () => {
    for (let offset = 1; offset <= visibleGlossaryTerms.length; offset += 1) {
      const term = visibleGlossaryTerms[(selectedGlossaryIndex + offset) % visibleGlossaryTerms.length];
      if (g.dirty.some((operation) => operation.term === term.source)) {
        setSelectedTerm(term.source);
        return;
      }
    }
  };
  // R7：TERM 正则命中 + 非法 pattern 行内报错（ECMAScript RegExp，非 POSIX）
  const { hits: bulkHitIndices, error: bulkRegexError } = useMemo(() => {
    try {
      return { hits: bulkHits(segments, bulkTerm), error: null as string | null };
    } catch (e) {
      return { hits: [] as number[], error: String(e) };
    }
  }, [segments, bulkTerm]);
  // R8b/R9：勾選跳過時，confirmed/已指派命中段隱藏（N/M/K/J 全按可見集計）
  const visibleHits = useMemo(() => {
    let hits = bulkHitIndices;
    if (bulkSkipConfirmed) {
      hits = hits.filter((idx) => {
        const seg = segments.find((s) => s.index === idx);
        return seg?.meta?.status !== "confirmed";
      });
    }
    if (bulkSkipAssigned) {
      hits = hits.filter((idx) => {
        const seg = segments.find((s) => s.index === idx);
        if (!seg) return false;
        const eff = effectiveSpeaker(seg, r.dirty);
        return !(eff && eff.trim() !== "");
      });
    }
    return hits;
  }, [bulkHitIndices, bulkSkipConfirmed, bulkSkipAssigned, segments, r.dirty]);
  // K = 隱藏的 confirmed 命中數；J = 隱藏的已指派命中數中非 confirmed 部分（K∩J 不重疊）
  const bulkConfirmedCount = useMemo(() => {
    if (bulkSkipConfirmed) {
      // 显式数 confirmed 命中段（不能用减法，两开关并集时减法会把 assigned 也算进 K）
      let count = 0;
      for (const idx of bulkHitIndices) {
        const seg = segments.find((s) => s.index === idx);
        if (seg?.meta?.status === "confirmed") count++;
      }
      return count;
    }
    // 未勾時 K = 選中段的 confirmed 數（R4 語義）
    let count = 0;
    for (const idx of bulkSelected) {
      const seg = segments.find((s) => s.index === idx);
      if (seg?.meta?.status === "confirmed") count++;
    }
    return count;
  }, [bulkSkipConfirmed, bulkHitIndices, bulkSelected, segments]);
  // J：勾選跳過已指派時，隱藏的已指派命中中非 confirmed 部分
  const bulkAssignedCount = useMemo(() => {
    if (!bulkSkipAssigned) return 0;
    // 在 skipConfirmed 也勾選時，K 已把 confirmed 藏了，J 只數非 confirmed 的已指派
    let count = 0;
    for (const idx of bulkHitIndices) {
      const seg = segments.find((s) => s.index === idx);
      if (!seg) continue;
      const eff = effectiveSpeaker(seg, r.dirty);
      const isAssigned = eff && eff.trim() !== "";
      const isConfirmed = seg.meta?.status === "confirmed";
      if (isAssigned && !isConfirmed) count++;
    }
    return count;
  }, [bulkSkipAssigned, bulkHitIndices, segments, r.dirty]);


  // R7：正则非法时清空选集（防残留 index 产非法 dirty）
  useEffect(() => {
    if (bulkRegexError) {
      setBulkSelected(new Set());
    }
  }, [bulkRegexError]);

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
    if (source != null) setInspectorOpen(true);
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
    // 指派即打開 inspector（桌面雙列本就常駐可見；<1024 抽屉展示確認結果）
    setInspectorOpen(true);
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

  // 批量 TERM 选集操作
  function handleBulkToggleSelect(index: number) {
    setBulkSelected((s) => {
      const next = new Set(s);
      if (next.has(index)) {
        next.delete(index);
      } else {
        next.add(index);
      }
      return next;
    });
  }

  // TERM 变化：命中集合随之改变，残留选集会指向非命中段 → 清空（implement.md 步骤 3）
  function handleBulkTermChange(v: string) {
    setBulkTerm(v);
    setBulkSelected(new Set());
  }

  function handleBulkSelectAll() {
    // R8b：全選 = 可見命中集（勾選跳過時不含 confirmed）
    setBulkSelected(new Set(visibleHits));
  }

  function handleBulkClear() {
    setBulkSelected(new Set());
  }

  // R8b：勾選跳過已確認時，把已選中的 confirmed index 移出選集（同 handler 內完成，無需 effect）
  function handleSkipConfirmedChange(checked: boolean) {
    setBulkSkipConfirmed(checked);
    if (checked) {
      setBulkSelected((prev) => {
        const next = new Set(prev);
        for (const idx of prev) {
          const seg = segments.find((s) => s.index === idx);
          if (seg?.meta?.status === "confirmed") {
            next.delete(idx);
          }
        }
        return next;
      });
    }
  }

  // R9：勾選跳過已指派時，把已選中的已指派 index 移出選集
  function handleSkipAssignedChange(checked: boolean) {
    setBulkSkipAssigned(checked);
    if (checked) {
      setBulkSelected((prev) => {
        const next = new Set(prev);
        for (const idx of prev) {
          const seg = segments.find((s) => s.index === idx);
          if (!seg) continue;
          const eff = effectiveSpeaker(seg, r.dirty);
          if (eff && eff.trim() !== "") {
            next.delete(idx);
          }
        }
        return next;
      });
    }
  }

  // 批量应用：对每个选中段调 handleAssign（生成 assign 脏操作），应用后清空选集、保留 TERM
  // R8/R9：勾选跳过时，有效应用集 = 选中 − confirmed − assigned
  function handleBulkApply() {
    if (bulkTargetSpeaker === null || bulkSelected.size === 0) return;
    const isConfirmed = (idx: number) => {
      const seg = segments.find((s) => s.index === idx);
      return seg?.meta?.status === "confirmed";
    };
    const isAssigned = (idx: number) => {
      const seg = segments.find((s) => s.index === idx);
      if (!seg) return false;
      const eff = effectiveSpeaker(seg, r.dirty);
      return !!(eff && eff.trim() !== "");
    };
    let effective = [...bulkSelected];
    if (bulkSkipConfirmed) {
      effective = effective.filter((idx) => !isConfirmed(idx));
    }
    if (bulkSkipAssigned) {
      effective = effective.filter((idx) => !isAssigned(idx));
    }
    if (effective.length === 0) return;
    for (const idx of effective) {
      handleAssign(idx, bulkTargetSpeaker);
    }
    setBulkSelected(new Set());
    // 保留 bulkTerm，用户可继续用同一 TERM 操作
  }

  // 切章守卫：dirty 非空时先确认（丢弃草稿才切换），防止旧章脏操作被提交到新章。
  function handleChapterChange(idx: number) {
    if (r.dirty.length > 0 && !window.confirm("有未保存改动，切换章节将丢弃这些改动。确定切换？")) {
      return;
    }
    // 旧章选集残留到新章会指向错误段 → 切章时清空全部 bulk 状态（spec §11.7）
    setBulkSelected(new Set());
    setBulkTerm("");
    setBulkTargetSpeaker(null);
    setBulkShowFull(false);
    setBulkSkipConfirmed(false);
    setBulkSkipAssigned(false);
    r.selectChapter(idx);
  }

  const inspectorChar: Character | null =
    (previewChar ? roster.find((c) => c.source === previewChar) ?? null : null) ??
    (r.inspectorChar ? roster.find((c) => c.source === r.inspectorChar) ?? null : null);

  // 分支按鈕樣式：active 高亮 accent-soft 底 + accent 字，idle 灰字 hover。
  const activeBtn = "rounded bg-accent-soft px-3 py-1.5 text-sm font-medium text-accent";
  const idleBtn = "ui-hover-surface rounded px-3 py-1.5 text-sm text-ink/60";

  return (
    <div className="app-shell flex">
      {/* 左側 Toolbar：書名 + 對話/術語兩分支按鈕（對標 vendor SidebarItem active 形） */}
      <aside className="hidden shrink-0 border-r border-ink/15 bg-white p-3 lg:block lg:w-48 xl:w-56" data-testid="toolbar">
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

      <main className="min-w-0 flex-1 overflow-x-clip">
        <header className="app-mobile-topbar flex items-center justify-between gap-3 border-b border-ink/15 bg-white px-4 pb-3 lg:hidden">
          <div className="min-w-0 truncate text-lg font-semibold">{r.bookTitle || "说话人审校"}</div>
          <nav className="flex shrink-0 rounded bg-ink/5 p-1" aria-label="審查面板">
            <button
              type="button"
              onClick={() => handleRouteChange("dialog")}
              className={`${route === "dialog" ? activeBtn : idleBtn} min-h-[44px]`}
            >
              對話審查
            </button>
            <button
              type="button"
              onClick={() => handleRouteChange("glossary")}
              className={`${route === "glossary" ? activeBtn : idleBtn} min-h-[44px]`}
            >
              術語審查
            </button>
          </nav>
        </header>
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
                    className="rounded border border-ink/20 px-2 py-1 text-[16px]"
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
                    <BulkAssignBar
                      bulkTerm={bulkTerm}
                      setBulkTerm={handleBulkTermChange}
                      hits={visibleHits}
                      selected={bulkSelected}
                      onToggleSelect={handleBulkToggleSelect}
                      onSelectAll={handleBulkSelectAll}
                      onClear={handleBulkClear}
                      targetSpeaker={bulkTargetSpeaker}
                      setTargetSpeaker={setBulkTargetSpeaker}
                      onApply={handleBulkApply}
                      showFull={bulkShowFull}
                      setShowFull={setBulkShowFull}
                      roster={roster}
                      confirmedCount={bulkConfirmedCount}
                      assignedCount={bulkAssignedCount}
                      regexError={bulkRegexError}
                      skipConfirmed={bulkSkipConfirmed}
                      onSkipConfirmedChange={handleSkipConfirmedChange}
                      skipAssigned={bulkSkipAssigned}
                      onSkipAssignedChange={handleSkipAssignedChange}
                    />
                  <div className="grid min-w-0 gap-4 lg:grid-cols-[minmax(0,1fr)_18rem] xl:grid-cols-[minmax(0,1fr)_20rem]">
                    <div className="app-segment-scroll min-w-0 overflow-x-clip overflow-y-auto rounded border border-ink/10" data-testid="segment-scroll-panel">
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
                          if (i != null) setInspectorOpen(true);
                          // 聚焦聯動 inspector（聚焦對話段時顯示其說話人）
                          if (i != null) {
                            const seg = segments.find((s) => s.index === i);
                            if (seg && typeof seg.meta?.speaker === "string") {
                              r.setInspectorChar(seg.meta.speaker);
                            }
                          }
                        }}
                        bulkTerm={bulkTerm}
                        showFull={bulkShowFull}
                        visibleHits={visibleHits}
                        selected={bulkSelected}
                        onToggleSelect={handleBulkToggleSelect}
                      />
                    </div>
                    {isDesktop && (
                      <div className="space-y-3">
                        <CharacterInspector character={inspectorChar} preview={previewActive} />
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>

            {r.chapter && (
              <div className="app-safe-bottom">
                <SaveBar
                  dirty={r.dirty}
                  saving={r.saving}
                  stale={r.stale}
                  onUndoAll={r.undoAll}
                  onUndoOne={r.undoDirty}
                  onSaveAll={r.saveAll}
                  roster={roster}
                  onRefresh={r.refreshChapter}
                />
              </div>
            )}
          </>
        ) : (
          <div className="min-h-0 p-4" data-testid="glossary-panel">
            <TermToolbar
              filters={g.filters}
              setFilter={g.setFilter}
              index={selectedGlossaryIndex}
              total={visibleGlossaryTerms.length}
              onFirst={() => selectGlossaryAt(0)}
              onLast={() => selectGlossaryAt(visibleGlossaryTerms.length - 1)}
              onPrev={() => selectGlossaryAt(selectedGlossaryIndex - 1)}
              onNext={() => selectGlossaryAt(selectedGlossaryIndex + 1)}
              onJumpDirty={jumpToDirtyGlossaryTerm}
              hasDirty={g.dirty.length > 0}
            />
            {g.error && (
              <div className="mt-3 rounded bg-red-100 px-3 py-2 text-sm text-red-700" data-testid="glossary-error">
                {g.error}
              </div>
            )}
            <div className="mt-3 grid min-w-0 items-start gap-3 lg:grid-cols-[minmax(0,1fr)_22rem]">
              <TermFocus
                terms={visibleGlossaryTerms}
                selectedTerm={selectedTerm}
                setSelectedTerm={setSelectedTerm}
                dirty={g.dirty}
                addDirty={g.addDirty}
                undoDirty={g.undoDirty}
              />
              <TermActionPanel
                term={selectedTerm}
                revision={g.glossaryRevision}
                editedFields={selectedGlossaryFields}
                onApplied={() => {
                  // 应用后重拉术语列表，同步 revision。
                  g.refresh();
                }}
                terms={g.terms}
                dirty={g.dirty}
                adopt={g.adopt}
                undoAll={g.undoAll}
                saveAll={g.saveAll}
                saving={g.saving}
                stale={g.stale}
              />
            </div>
          </div>
        )}
      </main>
      {route === "dialog" && !isDesktop && inspectorOpen && (
        <div
          className="fixed inset-0 z-30 flex items-end bg-ink/20 p-3"
          role="presentation"
          onClick={(e) => {
            // 點 backdrop 關閉（點 drawer 內部不冒泡關閉）
            if (e.target === e.currentTarget) setInspectorOpen(false);
          }}
        >
          <div
            className="app-inspector-drawer w-full overflow-y-auto rounded-lg border border-ink/15 bg-paper shadow-2xl"
            role="dialog"
            aria-modal="true"
            aria-label="角色檢視"
          >
            <div className="flex items-center justify-between gap-3 border-b border-ink/10 px-4 py-3">
              <span className="text-sm font-medium text-ink/70">角色檢視</span>
              <button
                type="button"
                className="rounded px-3 py-1.5 text-sm text-ink/60"
                onClick={() => setInspectorOpen(false)}
              >
                關閉
              </button>
            </div>
            <div className="p-3">
              <CharacterInspector character={inspectorChar} preview={previewActive} />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
