// LEGACY 聚焦工具栏：TermReviewWorkbench 已移除逐词前后导航；保留供旧独立调用方迁移。
import type { GlossaryFilters } from "../hooks/useGlossaryReview";

interface Props {
  filters: GlossaryFilters;
  setFilter: <K extends keyof GlossaryFilters>(key: K, value: GlossaryFilters[K]) => void;
  index: number;
  total: number;
  onPrev: () => void;
  onNext: () => void;
  onFirst: () => void;
  onLast: () => void;
  onJumpDirty: () => void;
  hasDirty: boolean;
}

const fieldCls = "rounded border border-ink/20 bg-white px-2 py-1 text-sm";

export function TermToolbar({
  filters,
  setFilter,
  index,
  total,
  onPrev,
  onNext,
  onFirst,
  onLast,
  onJumpDirty,
  hasDirty,
}: Props) {
  const position = total === 0 ? "0/0" : `${index + 1}/${total}`;
  const filterFields = (
    <div className="mt-2 flex flex-wrap gap-2 sm:mt-0 sm:contents">
      <label className="flex items-center gap-1 text-sm">
        <span className="text-ink/60">状态</span>
        <select
          value={filters.status ?? ""}
          onChange={(e) => setFilter("status", e.target.value || null)}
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
        <span className="text-ink/60">判定</span>
        <select
          value={filters.verdict ?? ""}
          onChange={(e) => setFilter("verdict", e.target.value || null)}
          className={fieldCls}
          data-testid="glossary-filter-verdict"
        >
          <option value="">全部</option>
          <option value="keep">keep</option>
          <option value="noise">noise</option>
        </select>
      </label>
    </div>
  );

  return (
    <section
      className="sticky top-0 z-20 -mx-4 border-y border-ink/10 bg-paper/95 px-4 py-3 backdrop-blur sm:mx-0 sm:rounded sm:border"
      data-testid="term-focus-toolbar"
    >
      <div className="flex flex-wrap items-center gap-2 sm:flex-nowrap sm:overflow-x-auto">
        <label className="min-w-[12rem] flex-1 sm:max-w-xs">
          <span className="sr-only">搜索</span>
          <input
            value={filters.search}
            onChange={(e) => setFilter("search", e.target.value)}
            className={`w-full ${fieldCls}`}
            placeholder="搜索源词或译法"
            data-testid="glossary-filter-search"
          />
        </label>
        <details className="sm:contents">
          <summary className="cursor-pointer rounded border border-ink/20 px-2 py-1 text-sm sm:hidden">筛选</summary>
          {filterFields}
        </details>
        <div className="ml-auto flex shrink-0 items-center gap-1 text-sm">
          <button type="button" onClick={onFirst} disabled={total === 0 || index === 0} className="rounded px-2 py-1 disabled:opacity-35">
            首
          </button>
          <button type="button" onClick={onPrev} disabled={total === 0 || index === 0} className="rounded border border-ink/20 px-2 py-1 disabled:opacity-35" data-testid="term-focus-prev">
            上一词
          </button>
          <output className="min-w-10 text-center font-medium tabular-nums" data-testid="term-focus-count">
            {position}
          </output>
          <button type="button" onClick={onNext} disabled={total === 0 || index >= total - 1} className="rounded border border-ink/20 px-2 py-1 disabled:opacity-35" data-testid="term-focus-next">
            下一词
          </button>
          <button type="button" onClick={onLast} disabled={total === 0 || index >= total - 1} className="rounded px-2 py-1 disabled:opacity-35">
            末
          </button>
        </div>
        <button
          type="button"
          onClick={onJumpDirty}
          disabled={!hasDirty}
          className="shrink-0 rounded border border-accent/30 px-2 py-1 text-sm text-accent disabled:opacity-35"
        >
          下一处改动
        </button>
      </div>
    </section>
  );
}
