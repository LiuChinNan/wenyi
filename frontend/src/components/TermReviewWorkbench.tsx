// 术语审校工作台：hook 保持服务端/草稿真相，本组件只持有选择、排序和滚动视图状态。
import { useEffect, useMemo, useState } from "react";
import { TermActionPanel } from "./TermActionPanel";
import type { ActionTab } from "./TermActionPanel";
import { EditableTermGrid } from "./EditableTermGrid";
import type { EffectiveTermRow, GridRow } from "./EditableTermGrid";
import { TermToolPanel } from "./TermToolPanel";
import type { TermSort } from "./TermToolPanel";
import type { GlossaryFilters } from "../hooks/useGlossaryReview";
import type { GlossaryDirtyOp, GlossaryTermRow } from "../types";
import { useGrepCounts } from "../hooks/useGrepCounts";

interface Props {
  terms: GlossaryTermRow[];
  filters: GlossaryFilters;
  setFilter: <K extends keyof GlossaryFilters>(key: K, value: GlossaryFilters[K]) => void;
  dirty: GlossaryDirtyOp[];
  revision: string;
  saving: boolean;
  stale: boolean;
  addDirty: (op: GlossaryDirtyOp) => void;
  undoAll: () => void;
  saveAll: () => void;
  refresh: () => void;
  adopt: (term: string) => void;
  markStale: () => void;
}

function compareValue(left: string, right: string): number {
  if (!left && right) return 1;
  if (left && !right) return -1;
  return left.localeCompare(right, "zh-Hant");
}

export function TermReviewWorkbench({ terms, filters, setFilter, dirty, revision, saving, stale, addDirty, undoAll, saveAll, refresh, adopt, markStale }: Props) {
  const [selectedSource, setSelectedSource] = useState<string | null>(null);
  const [sort, setSort] = useState<TermSort>({ field: "grep_count", direction: "desc" });
  const [scrollTarget, setScrollTarget] = useState<string | null>(null);
  const [scrollSequence, setScrollSequence] = useState(0);
  const [actionTab, setActionTab] = useState<ActionTab>("nlp");
  const dirtyBySource = useMemo(() => new Map(dirty.map((op) => [op.term, op])), [dirty]);
  const filteredRows = useMemo(() => {
    const rows: GridRow[] = terms
      .filter((term) => !filters.verdict || term.verdict === filters.verdict)
      .map((serverRow) => {
        const patch = dirtyBySource.get(serverRow.source);
        const effectiveRow: EffectiveTermRow = {
          ...serverRow,
          target: patch?.target ?? serverRow.target,
          type: patch?.type ?? serverRow.type,
          type_secondary: patch?.subtype ?? serverRow.type_secondary,
          gender: patch?.gender ?? serverRow.gender,
          note: patch?.note ?? serverRow.note,
          extra: patch?.extra ?? "",
          alias_to: patch?.alias_to ?? "",
          canonical: patch?.canonical ?? false,
        };
        return { serverRow, effectiveRow, dirtyOp: patch };
      });
    return rows;
  }, [dirtyBySource, filters.verdict, terms]);
  const grepCounts = useGrepCounts(filteredRows.map((row) => row.serverRow.source));
  const visibleRows = useMemo(() => {
    return filteredRows.map((row) => ({ ...row, grepCount: grepCounts.get(row.serverRow.source) })).sort((left, right) => {
       const field = sort.field;
       const order = field === "grep_count"
         ? (left.grepCount ?? -1) - (right.grepCount ?? -1)
         : compareValue(left.effectiveRow[field], right.effectiveRow[field]);
       const withSecondarySource = order || left.serverRow.source.localeCompare(right.serverRow.source, "zh-Hant");
       return sort.direction === "asc" ? withSecondarySource : -withSecondarySource;
     });
  }, [filteredRows, grepCounts, sort]);

  useEffect(() => {
    if (selectedSource && !visibleRows.some((row) => row.serverRow.source === selectedSource)) setSelectedSource(null);
  }, [selectedSource, visibleRows]);

  const selected = selectedSource ? visibleRows.find((row) => row.serverRow.source === selectedSource) : undefined;

  function edit(source: string, patch: Omit<GlossaryDirtyOp, "term" | "prev">, prev: GlossaryTermRow) {
    addDirty({ term: source, prev, ...patch });
  }

  function locateDirty() {
    const dirtyRows = visibleRows.filter((row) => row.dirtyOp);
    if (dirtyRows.length === 0) return;
    const currentIndex = dirtyRows.findIndex((row) => row.serverRow.source === selectedSource);
    const next = dirtyRows[(currentIndex + 1) % dirtyRows.length];
    setSelectedSource(next.serverRow.source);
    setScrollTarget(next.serverRow.source);
    setScrollSequence((value) => value + 1);
  }

  const selectedFields = selected ? {
    target: selected.effectiveRow.target,
    type: selected.effectiveRow.type,
    subtype: selected.effectiveRow.type_secondary,
    gender: selected.effectiveRow.gender,
    extra: selected.effectiveRow.extra,
    alias_to: selected.effectiveRow.alias_to,
    canonical: selected.effectiveRow.canonical,
    keep: selected.effectiveRow.keep,
  } : {};

  return (
    <div className="min-w-0" data-testid="term-review-workbench">
      <TermToolPanel
        filters={filters}
        setFilter={setFilter}
        sort={sort}
        setSort={setSort}
        visibleCount={visibleRows.length}
        totalCount={terms.length}
        dirty={dirty}
        terms={terms}
        saving={saving}
        stale={stale}
        onLocateDirty={locateDirty}
        onUndoAll={undoAll}
        onSaveAll={saveAll}
        onRefresh={refresh}
      />
      <EditableTermGrid rows={visibleRows} selectedSource={selectedSource} scrollTarget={scrollTarget} scrollSequence={scrollSequence} onSelectSource={setSelectedSource} onEdit={edit} />
      <div className="mt-3">
        <TermActionPanel
          term={selectedSource}
          revision={revision}
          editedFields={selectedFields}
          onApplied={refresh}
          terms={terms}
          adopt={adopt}
          mutationBlocked={stale || saving}
          onStale={markStale}
          actionTab={actionTab}
          onActionTabChange={setActionTab}
        />
      </div>
    </div>
  );
}
