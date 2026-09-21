// LEGACY wrapper：产品入口已改用 TermReviewWorkbench；保留此组件供独立调用方迁移。
import type { GlossaryFilters } from "../hooks/useGlossaryReview";
import type { GlossaryDirtyOp, GlossaryTermRow } from "../types";
import { isGlossaryTypeValid, TermCard } from "./TermCard";

interface Props {
  terms: GlossaryTermRow[];
  filters: GlossaryFilters;
  setFilter: <K extends keyof GlossaryFilters>(key: K, value: GlossaryFilters[K]) => void;
  dirty: GlossaryDirtyOp[];
  addDirty: (op: GlossaryDirtyOp) => void;
  undoDirty: (term: string) => void;
  undoAll: () => void;
  saveAll: () => void;
  saving: boolean;
  stale: boolean;
  onSelectTerm?: (term: string) => void;
}

export function GlossaryGrid({
  terms,
  filters,
  setFilter,
  dirty,
  addDirty,
  undoDirty,
  undoAll,
  saveAll,
  saving,
  stale,
  onSelectTerm,
}: Props) {
  const visible = terms.filter((term) => !filters.verdict || term.verdict === filters.verdict);
  const blocked = dirty.some((op) => {
    const effectiveType = op.type ?? terms.find((term) => term.source === op.term)?.type ?? "";
    return !isGlossaryTypeValid(effectiveType);
  });

  return (
    <div className="space-y-3" data-testid="glossary-grid">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <label className="flex items-center gap-1">
          状态
          <select
            value={filters.status ?? ""}
            onChange={(event) => setFilter("status", event.target.value || null)}
            className="rounded border border-ink/20 px-2 py-1 text-sm"
            data-testid="glossary-filter-status"
          >
            <option value="">全部</option>
            <option value="ok">ok</option>
            <option value="conflict">conflict</option>
            <option value="retired">retired</option>
          </select>
        </label>
        <label className="flex items-center gap-1">
          判定
          <select
            value={filters.verdict ?? ""}
            onChange={(event) => setFilter("verdict", event.target.value || null)}
            className="rounded border border-ink/20 px-2 py-1 text-sm"
            data-testid="glossary-filter-verdict"
          >
            <option value="">全部</option>
            <option value="keep">keep</option>
            <option value="noise">noise</option>
          </select>
        </label>
        <label className="flex items-center gap-1">
          搜索
          <input
            value={filters.search}
            onChange={(event) => setFilter("search", event.target.value)}
            className="rounded border border-ink/20 px-2 py-1 text-sm"
            placeholder="source / target 子串"
            data-testid="glossary-filter-search"
          />
        </label>
      </div>

      <div className="space-y-2">
        {visible.map((row) => (
          <TermCard
            key={row.source}
            row={row}
            dirtyOp={dirty.find((op) => op.term === row.source)}
            addDirty={addDirty}
            undoDirty={undoDirty}
            onSelectTerm={onSelectTerm}
          />
        ))}
        {visible.length === 0 && (
          <div className="rounded border border-dashed border-ink/20 p-4 text-center text-sm text-ink/50">无匹配术语</div>
        )}
      </div>

      <div className="sticky bottom-0 border-t border-ink/15 bg-white p-3" data-testid="glossary-save-bar">
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span data-testid="glossary-dirty-count">
            {dirty.length > 0 ? `未保存改动：${dirty.length} 条` : "无未保存改动"}
          </span>
          {stale && (
            <span className="rounded bg-red-100 px-2 py-0.5 text-xs text-red-700" data-testid="glossary-stale-flag">
              术语表已变更（stale）：草稿已保留，请刷新
            </span>
          )}
          {blocked && (
            <span className="rounded bg-amber-100 px-2 py-0.5 text-xs text-amber-700" data-testid="glossary-blocked-flag">
              存在白名单外类型，请先选择有效类型
            </span>
          )}
          {dirty.length > 0 && (
            <div className="ml-auto flex items-center gap-2">
              <button type="button" onClick={undoAll} className="rounded border border-ink/20 px-2 py-1" data-testid="glossary-undo-all">
                撤销全部
              </button>
              <button
                type="button"
                onClick={saveAll}
                disabled={saving || blocked}
                className="rounded bg-accent px-3 py-1 text-white disabled:opacity-50"
                data-testid="glossary-save-all"
              >
                {saving ? "保存中…" : "全部保存"}
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
