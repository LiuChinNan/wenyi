// 术语工作台工具条：筛选、前端排序与保存入口集中，避免 1000 行审校时四处找操作。
import { isGlossaryTypeValid } from "../types";
import type { GlossaryDirtyOp, GlossaryTermRow } from "../types";
import type { GlossaryFilters } from "../hooks/useGlossaryReview";

export type TermSortField = "source" | "type" | "gender" | "grep_count";
export type TermSort = { field: TermSortField; direction: "asc" | "desc" };

interface Props {
  filters: GlossaryFilters;
  setFilter: <K extends keyof GlossaryFilters>(key: K, value: GlossaryFilters[K]) => void;
  sort: TermSort;
  setSort: (sort: TermSort) => void;
  visibleCount: number;
  totalCount: number;
  dirty: GlossaryDirtyOp[];
  terms: GlossaryTermRow[];
  saving: boolean;
  stale: boolean;
  selected: GlossaryTermRow | undefined;
  mutationBlocked: boolean;
  onLocateDirty: () => void;
  onUndoAll: () => void;
  onSaveAll: () => void;
  onRefresh: () => void;
  onResolve: (term: string) => void;
  onConfirm: (term: string) => void;
  onUnconfirm: (term: string) => void;
  onRetire: (term: string) => void;
}

const fieldCls = "min-h-9 rounded border border-ink/20 bg-white px-2 py-1 text-sm";

export function TermToolPanel({
  filters,
  setFilter,
  sort,
  setSort,
  visibleCount,
  totalCount,
  dirty,
  terms,
  saving,
  stale,
  selected,
  mutationBlocked,
  onLocateDirty,
  onUndoAll,
  onSaveAll,
  onRefresh,
  onResolve,
  onConfirm,
  onUnconfirm,
  onRetire,
}: Props) {
  const blocked = dirty.some((op) => {
    const effectiveType = op.type ?? terms.find((term) => term.source === op.term)?.type ?? "";
    return !isGlossaryTypeValid(effectiveType);
  });

  function toggleSort(field: TermSortField) {
    setSort({
      field,
      direction: sort.field === field && sort.direction === "asc" ? "desc" : "asc",
    });
  }

  const selectionBlockReason = saving
    ? "儲存中，請稍候"
    : stale
      ? "術語表已變更，請先重新整理"
      : dirty.length > 0
        ? "有未儲存草稿，請先全部儲存或撤銷"
        : null;
  const selectedRetired = selected?.status === "retired";
  const openConflictCount = selected?.open_conflict_count ?? 0;
  const selectionState = selectedRetired
    ? "已退役"
    : openConflictCount > 0
      ? `待裁決 ${openConflictCount} 筆`
      : selected?.keep
        ? "已確認"
        : "待確認";

  return (
    <section
      className="term-review-toolbar sticky top-0 z-20 -mx-4 border-y border-ink/10 bg-paper/95 px-4 py-3 backdrop-blur sm:mx-0 sm:rounded sm:border"
      data-testid="term-focus-toolbar"
    >
      <div className="flex flex-wrap items-center gap-2">
        <label className="min-w-[12rem] flex-1 sm:max-w-xs">
          <span className="sr-only">搜索</span>
          <input
            value={filters.search}
            onChange={(event) => setFilter("search", event.target.value)}
            className={`w-full ${fieldCls}`}
            placeholder="搜索源词或译法"
            data-testid="glossary-filter-search"
          />
        </label>
        <label className="flex items-center gap-1 text-sm">
          <span className="text-ink/60">状态</span>
          <select
            value={filters.status ?? ""}
            onChange={(event) => setFilter("status", event.target.value || null)}
            className={fieldCls}
            data-testid="glossary-filter-status"
          >
            <option value="">全部</option>
            <option value="ok">ok</option>
            <option value="conflict">conflict</option>
            <option value="retired">retired</option>
          </select>
        </label>
        <label className="flex items-center gap-1 text-sm">
          <span className="text-ink/60">确认</span>
          <select
            value={filters.confirmation}
            onChange={(event) => setFilter("confirmation", event.target.value as GlossaryFilters["confirmation"])}
            className={fieldCls}
            data-testid="glossary-filter-confirmation"
          >
            <option value="unconfirmed">待审</option>
            <option value="confirmed">已确认</option>
            <option value="all">全部</option>
          </select>
        </label>
        <label className="flex items-center gap-1 text-sm">
          <span className="text-ink/60">判定</span>
          <select
            value={filters.verdict ?? ""}
            onChange={(event) => setFilter("verdict", event.target.value || null)}
            className={fieldCls}
            data-testid="glossary-filter-verdict"
          >
            <option value="">全部</option>
            <option value="keep">keep</option>
            <option value="noise">noise</option>
          </select>
        </label>
        <div className="flex items-center gap-1 text-sm" aria-label="排序">
          {(["grep_count", "source", "type", "gender"] as const).map((field) => {
            const active = sort.field === field;
            const label = field === "grep_count" ? "命中数" : field === "source" ? "源词" : field === "type" ? "类型" : "性别";
            return (
              <button
                key={field}
                type="button"
                onClick={() => toggleSort(field)}
                className={`min-h-9 rounded border px-2 py-1 ${active ? "border-accent bg-accent/10 text-accent" : "border-ink/20"}`}
                aria-pressed={active}
                data-testid={`glossary-sort-${field}`}
              >
                {label}{active ? (sort.direction === "asc" ? " ↑" : " ↓") : ""}
              </button>
            );
          })}
        </div>
        <output className="ml-auto shrink-0 text-sm tabular-nums text-ink/70" data-testid="glossary-visible-count">
          已显示 {visibleCount} / 总 {totalCount}
        </output>
        <span className="shrink-0 text-sm tabular-nums" data-testid="glossary-dirty-count">
          {dirty.length > 0 ? `未保存改动：${dirty.length} 条` : "无未保存改动"}
        </span>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
        <button
          type="button"
          onClick={onLocateDirty}
          disabled={dirty.length === 0}
          className="min-h-9 rounded border border-accent/30 px-2 py-1 text-accent disabled:opacity-35"
          data-testid="glossary-locate-dirty"
        >
          定位下一条草稿
        </button>
        <button type="button" onClick={onRefresh} className="min-h-9 rounded border border-ink/20 px-2 py-1" data-testid="glossary-refresh">
          刷新
        </button>
        {stale && <span className="rounded bg-red-100 px-2 py-1 text-xs text-red-700" data-testid="glossary-stale-flag">术语表已变更：草稿已保留，请刷新</span>}
        {blocked && <span className="rounded bg-amber-100 px-2 py-1 text-xs text-amber-700" data-testid="glossary-blocked-flag">存在无效类型，请先选择有效类型</span>}
        {dirty.length > 0 && (
          <div className="ml-auto flex items-center gap-2">
            <button type="button" onClick={onUndoAll} className="min-h-9 rounded border border-ink/20 px-2 py-1" data-testid="glossary-undo-all">
              撤销全部
            </button>
            <button
              type="button"
              onClick={onSaveAll}
              disabled={saving || stale || blocked}
              className="min-h-9 rounded bg-accent px-3 py-1 text-white disabled:opacity-50"
              data-testid="glossary-save-all"
            >
              {saving ? "保存中…" : "全部保存"}
            </button>
          </div>
        )}
      </div>
      {selected && (
        <section
          className="mt-3 border-t border-ink/10 pt-3"
          aria-label="選中詞動作"
          data-testid="term-selection-actions"
        >
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <div className="min-w-0">
              <span className="text-ink/55">選中詞</span>
              <strong className="ml-2 break-all">{selected.source}</strong>
              <span className="ml-2 rounded bg-ink/5 px-2 py-1 text-xs text-ink/70" data-testid="glossary-selection-state">
                {selectionState}
              </span>
            </div>
            {!selectedRetired && (
              <div className="ml-auto flex flex-wrap items-center gap-2">
                {openConflictCount > 0 ? (
                  <button
                    type="button"
                    onClick={() => onResolve(selected.source)}
                    disabled={mutationBlocked}
                    title={selectionBlockReason ?? undefined}
                    className="min-h-9 rounded bg-accent px-3 py-1 text-white disabled:opacity-50"
                    data-testid="glossary-resolve"
                  >
                    處理衝突
                  </button>
                ) : selected.keep ? (
                  <button
                    type="button"
                    onClick={() => onUnconfirm(selected.source)}
                    disabled={mutationBlocked}
                    title={selectionBlockReason ?? undefined}
                    className="min-h-9 rounded border border-ink/30 bg-white px-3 py-1 disabled:opacity-50"
                    data-testid="glossary-unconfirm"
                  >
                    取消確認
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => onConfirm(selected.source)}
                    disabled={mutationBlocked}
                    title={selectionBlockReason ?? undefined}
                    className="min-h-9 rounded bg-accent px-3 py-1 text-white disabled:opacity-50"
                    data-testid="glossary-confirm"
                  >
                    確認
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => onRetire(selected.source)}
                  disabled={mutationBlocked}
                  title={selectionBlockReason ?? undefined}
                  className="min-h-9 rounded border border-red-300 bg-white px-3 py-1 text-red-700 disabled:opacity-50"
                  data-testid="glossary-retire-selected"
                >
                  退役…
                </button>
              </div>
            )}
            {selectedRetired && <span className="text-sm text-ink/55">此詞已退役，僅供檢視。</span>}
          </div>
          {selectionBlockReason && !selectedRetired && (
            <p className="mt-2 text-xs text-amber-700" data-testid="glossary-selection-blocked-reason">{selectionBlockReason}</p>
          )}
        </section>
      )}
    </section>
  );
}
