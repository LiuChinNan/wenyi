// 术语审查 grid（定）：book-scoped 术语列表，verdict/reason/keep/status 只读，
// source/target/type(白名单 enum)/subtype/gender(enum)/extra 可编辑 → 逐词 dirty，
// 白名单外 type 客户端拦截，保存经 POST /api/v1/glossary/fix。
import type { GlossaryFilters } from "../hooks/useGlossaryReview";
import { GENDER_OPTIONS, TERM_TYPE_PRIMARY_ORDER } from "../types";
import type { GlossaryDirtyOp, GlossaryTermRow } from "../types";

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
  // 点击行 → 选中该术语（驱动下方 grep scroller）
  onSelectTerm?: (term: string) => void;
}

// 该词当前 type 是否在白名单内（白名单外 → 客户端拦截保存）。
function isTypeValid(type: string): boolean {
  return TERM_TYPE_PRIMARY_ORDER.includes(type);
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
  // verdict 客户端过滤（status/search 已由服务端过滤）。
  const visible = terms.filter((t) => !filters.verdict || t.verdict === filters.verdict);

  // 该词是否有草稿（用于显示编辑值）。
  const dirtyOf = (source: string) => dirty.find((d) => d.term === source);

  // 保存拦截：任一草稿词的有效 type 不在白名单 → 禁用保存。
  const blocked = dirty.some((d) => {
    const effType = d.type ?? terms.find((t) => t.source === d.term)?.type ?? "";
    return !isTypeValid(effType);
  });

  const inputCls = "rounded border border-ink/20 px-2 py-1 text-sm";
  const selectCls = "rounded border border-ink/20 px-2 py-1 text-sm";

  return (
    <div className="space-y-3" data-testid="glossary-grid">
      {/* 筛选栏：status（服务端）/verdict（客户端）/search（服务端） */}
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <label className="flex items-center gap-1">
          状态
          <select
            value={filters.status ?? ""}
            onChange={(e) => setFilter("status", e.target.value || null)}
            className={selectCls}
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
            onChange={(e) => setFilter("verdict", e.target.value || null)}
            className={selectCls}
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
            onChange={(e) => setFilter("search", e.target.value)}
            className={inputCls}
            placeholder="source / target 子串"
            data-testid="glossary-filter-search"
          />
        </label>
      </div>

      {/* 术语行 */}
      <div className="space-y-2">
        {visible.map((row) => {
          const d = dirtyOf(row.source);
          const effTarget = d?.target ?? row.target;
          const effType = d?.type ?? row.type;
          const effSubtype = d?.subtype ?? row.type_secondary;
          const effGender = d?.gender ?? row.gender;
          const effExtra = d?.extra ?? "";
          return (
            <div
              key={row.source}
              className="rounded border border-ink/10 p-3"
              data-testid={`glossary-row-${row.source}`}
            >
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
                {/* source（只读，主键）+ 查看命中按鈕（驅動下方 grep scroller） */}
                <div className="font-medium">
                  <span className="text-ink/50">源词</span>
                  <div className="flex items-center gap-2">
                    {row.source}
                    {onSelectTerm && (
                      <button
                        type="button"
                        onClick={() => onSelectTerm(row.source)}
                        className="text-xs text-accent underline"
                        data-testid={`glossary-select-${row.source}`}
                      >
                        查看命中
                      </button>
                    )}
                  </div>
                </div>
                {/* target 可编辑 */}
                <label className="flex flex-col gap-0.5">
                  <span className="text-ink/50">译法</span>
                  <input
                    value={effTarget}
                    onChange={(e) =>
                      addDirty({ term: row.source, target: e.target.value, prev: row })
                    }
                    className={inputCls}
                    data-testid={`glossary-target-${row.source}`}
                  />
                </label>
                {/* type 白名单 enum（白名单外客户端拦截） */}
                <label className="flex flex-col gap-0.5">
                  <span className="text-ink/50">类型</span>
                  <select
                    value={isTypeValid(effType) ? effType : ""}
                    onChange={(e) =>
                      addDirty({ term: row.source, type: e.target.value, prev: row })
                    }
                    className={selectCls}
                    data-testid={`glossary-type-${row.source}`}
                  >
                    {!isTypeValid(effType) && <option value="">（选择类型）</option>}
                    {TERM_TYPE_PRIMARY_ORDER.map((t) => (
                      <option key={t} value={t}>
                        {t}
                      </option>
                    ))}
                  </select>
                </label>
                {/* subtype 可编辑 */}
                <label className="flex flex-col gap-0.5">
                  <span className="text-ink/50">子类型</span>
                  <input
                    value={effSubtype}
                    onChange={(e) =>
                      addDirty({ term: row.source, subtype: e.target.value, prev: row })
                    }
                    className={inputCls}
                    data-testid={`glossary-subtype-${row.source}`}
                  />
                </label>
                {/* gender enum（unknown/male/female） */}
                <label className="flex flex-col gap-0.5">
                  <span className="text-ink/50">性别</span>
                  <select
                    value={GENDER_OPTIONS.includes(effGender) ? effGender : "unknown"}
                    onChange={(e) =>
                      addDirty({ term: row.source, gender: e.target.value, prev: row })
                    }
                    className={selectCls}
                    data-testid={`glossary-gender-${row.source}`}
                  >
                    {GENDER_OPTIONS.map((g) => (
                      <option key={g} value={g}>
                        {g}
                      </option>
                    ))}
                  </select>
                </label>
                {/* extra 可编辑 */}
                <label className="flex flex-col gap-0.5">
                  <span className="text-ink/50">备注</span>
                  <input
                    value={effExtra}
                    onChange={(e) =>
                      addDirty({ term: row.source, extra: e.target.value, prev: row })
                    }
                    className={inputCls}
                    data-testid={`glossary-extra-${row.source}`}
                  />
                </label>
                {/* 只读展示：verdict / reason / keep / status / aliases / note */}
                <div className="flex flex-col gap-0.5">
                  <span className="text-ink/50">判定</span>
                  <span data-testid={`glossary-verdict-${row.source}`}>{row.verdict}</span>
                </div>
                <div className="flex flex-col gap-0.5">
                  <span className="text-ink/50">原因</span>
                  <span className="text-ink/70" data-testid={`glossary-reason-${row.source}`}>
                    {row.reason || "—"}
                  </span>
                </div>
                <div className="flex flex-col gap-0.5">
                  <span className="text-ink/50">保留</span>
                  <span
                    className={row.keep ? "text-accent" : "text-ink/50"}
                    data-testid={`glossary-keep-${row.source}`}
                  >
                    {row.keep ? "是" : "否"}
                  </span>
                </div>
                <div className="flex flex-col gap-0.5">
                  <span className="text-ink/50">状态</span>
                  <span data-testid={`glossary-status-${row.source}`}>{row.status}</span>
                </div>
                <div className="flex flex-col gap-0.5">
                  <span className="text-ink/50">别名</span>
                  <span className="text-ink/70">{row.aliases.join("、") || "—"}</span>
                </div>
                <div className="flex flex-col gap-0.5">
                  <span className="text-ink/50">备注</span>
                  <span className="text-ink/70">{row.note || "—"}</span>
                </div>
              </div>
              {d && (
                <div className="mt-2">
                  <button
                    type="button"
                    onClick={() => undoDirty(row.source)}
                    className="text-xs text-accent underline"
                    data-testid={`glossary-undo-one-${row.source}`}
                  >
                    撤销此词
                  </button>
                </div>
              )}
            </div>
          );
        })}
        {visible.length === 0 && (
          <div className="rounded border border-dashed border-ink/20 p-4 text-center text-sm text-ink/50">
            无匹配术语
          </div>
        )}
      </div>

      {/* 保存栏（SaveBar 形）：计数 + 撤销 + 全部保存（白名单外 type 拦截） */}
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
          <div className="ml-auto flex items-center gap-2">
            {dirty.length > 0 && (
              <>
                <button
                  type="button"
                  onClick={undoAll}
                  className="rounded border border-ink/20 px-2 py-1"
                  data-testid="glossary-undo-all"
                >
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
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
