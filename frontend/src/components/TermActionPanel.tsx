// 术语行动面板：选集、研议、采纳共用当前聚焦词；保存统一留在工作台工具条。
import { useState } from "react";
import { GrepScroller } from "./GrepScroller";
import { RefineChat } from "./RefineChat";
import type { GlossaryTermRow } from "../types";

export type ActionTab = "nlp" | "refine";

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
  adopt: (term: string) => void;
  mutationBlocked: boolean;
  onStale: () => void;
  actionTab: ActionTab;
  onActionTabChange: (tab: ActionTab) => void;
}

export function TermActionPanel({
  term,
  revision,
  editedFields,
  onApplied,
  terms,
  adopt,
  mutationBlocked,
  onStale,
  actionTab,
  onActionTabChange,
}: Props) {
  const [occurrenceCount, setOccurrenceCount] = useState(0);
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
          disabled={!term || mutationBlocked}
          className={`w-full rounded px-3 py-2 text-sm font-medium disabled:opacity-50 ${
            needsAdoption
              ? "bg-accent text-white shadow-sm"
              : "border border-ink/20 bg-white text-ink/50"
          }`}
          data-testid="glossary-adopt"
        >
          {needsAdoption ? "采纳此词" : "已采纳"}
        </button>
        <div className="term-action-tabs" role="tablist" aria-label="术语行动区">
          <button
            type="button"
            role="tab"
            aria-selected={actionTab === "nlp"}
            onClick={() => onActionTabChange("nlp")}
            className={actionTab === "nlp" ? "bg-accent text-white" : "border border-ink/20 bg-white"}
            data-testid="term-action-tab-nlp"
          >
            NLP Fix（{occurrenceCount}）
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={actionTab === "refine"}
            onClick={() => onActionTabChange("refine")}
            className={actionTab === "refine" ? "bg-accent text-white" : "border border-ink/20 bg-white"}
            data-testid="term-action-tab-refine"
          >
            研议
          </button>
        </div>
        <section className="term-action-pane" data-active={actionTab === "nlp"} aria-label="NLP Fix">
          <GrepScroller term={term} revision={revision} editedFields={editedFields} onApplied={onApplied} mutationBlocked={mutationBlocked} onStale={onStale} onOccurrenceCountChange={setOccurrenceCount} />
        </section>
        <section className="term-action-pane" data-active={actionTab === "refine"} aria-label="术语研议">
          <RefineChat term={term} revision={revision} onApplied={onApplied} mutationBlocked={mutationBlocked} onStale={onStale} />
        </section>
      </div>
    </aside>
  );
}
