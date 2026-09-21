// 术语行动面板：选集、研议、保存共用当前聚焦词，移动端贴底、桌面固定右列。
import { GrepScroller } from "./GrepScroller";
import { RefineChat } from "./RefineChat";
import { isGlossaryTypeValid } from "./TermCard";
import type { GlossaryDirtyOp, GlossaryTermRow } from "../types";

interface Props {
  term: string | null;
  revision: string;
  editedFields: {
    target?: string;
    type?: string;
    subtype?: string;
    gender?: string;
    extra?: string;
    alias_to?: string;
    canonical?: boolean;
    keep?: boolean;
  };
  onApplied: () => void;
  terms: GlossaryTermRow[];
  dirty: GlossaryDirtyOp[];
  adopt: (term: string) => void;
  undoAll: () => void;
  saveAll: () => void;
  saving: boolean;
  stale: boolean;
}

export function TermActionPanel({
  term,
  revision,
  editedFields,
  onApplied,
  terms,
  dirty,
  adopt,
  undoAll,
  saveAll,
  saving,
  stale,
}: Props) {
  const blocked = dirty.some((op) => {
    const effectiveType = op.type ?? terms.find((termRow) => termRow.source === op.term)?.type ?? "";
    return !isGlossaryTypeValid(effectiveType);
  });
  const focusedTerm = term ? terms.find((termRow) => termRow.source === term) : undefined;
  // 后端把有未决冲突的术语标为 conflict，故 status 已是冲突状态的单一前端投影。
  const needsAdoption = focusedTerm?.status !== "ok";

  return (
    <aside
      className="sticky bottom-0 z-10 -mx-4 border-t border-ink/15 bg-paper p-4 shadow-[0_-10px_24px_rgb(26_26_26_/_0.08)] sm:mx-0 sm:rounded sm:border lg:top-20 lg:max-h-[calc(100vh-6rem)] lg:overflow-y-auto"
      data-testid="term-focus-action"
    >
      <div className="space-y-3">
        <button
          type="button"
          onClick={() => term && adopt(term)}
          disabled={!term}
          className={`w-full rounded px-3 py-2 text-sm font-medium disabled:opacity-50 ${
            needsAdoption
              ? "bg-accent text-white shadow-sm"
              : "border border-ink/20 bg-white text-ink/50"
          }`}
          data-testid="glossary-adopt"
        >
          {needsAdoption ? "采纳此词" : "已采纳"}
        </button>
        <GrepScroller term={term} revision={revision} editedFields={editedFields} onApplied={onApplied} />
        <RefineChat term={term} revision={revision} onApplied={onApplied} />
        <div className="border-t border-ink/15 pt-3" data-testid="glossary-save-bar">
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <span data-testid="glossary-dirty-count">
              {dirty.length > 0 ? `未保存改动：${dirty.length} 条` : "无未保存改动"}
            </span>
            {stale && (
              <span className="rounded bg-red-100 px-2 py-0.5 text-xs text-red-700" data-testid="glossary-stale-flag">
                术语表已变更：草稿已保留，请刷新
              </span>
            )}
            {blocked && (
              <span className="rounded bg-amber-100 px-2 py-0.5 text-xs text-amber-700" data-testid="glossary-blocked-flag">
                存在无效类型，请先选择有效类型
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
    </aside>
  );
}
