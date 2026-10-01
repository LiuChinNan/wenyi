// 术语审校工作台：hook 保持服务端/草稿真相，本组件只持有选择、排序和滚动视图状态。
import { useEffect, useMemo, useRef, useState } from "react";
import { TermActionPanel } from "./TermActionPanel";
import type { ActionTab } from "./TermActionPanel";
import { EditableTermGrid } from "./EditableTermGrid";
import type { EffectiveTermRow, GridRow } from "./EditableTermGrid";
import { TermToolPanel } from "./TermToolPanel";
import type { TermSort } from "./TermToolPanel";
import type { GlossaryFilters } from "../hooks/useGlossaryReview";
import type { GlossaryDirtyOp, GlossaryTermRow } from "../types";

interface Props {
  terms: GlossaryTermRow[];
  filters: GlossaryFilters;
  setFilter: <K extends keyof GlossaryFilters>(key: K, value: GlossaryFilters[K]) => void;
  dirty: GlossaryDirtyOp[];
  revision: string;
  saving: boolean;
  stale: boolean;
  grepCountsAvailable: boolean;
  grepCounts: Record<string, number>;
  appliedListEpoch: number;
  addDirty: (op: GlossaryDirtyOp) => void;
  undoAll: () => void;
  saveAll: () => void;
  refresh: () => void;
  adopt: (term: string) => Promise<boolean>;
  confirm: (term: string) => Promise<boolean>;
  unconfirm: (term: string) => Promise<boolean>;
  retire: (term: string) => Promise<boolean>;
  markStale: () => void;
}

function compareValue(left: string, right: string): number {
  if (!left && right) return 1;
  if (left && !right) return -1;
  return left.localeCompare(right, "zh-Hant");
}

export function TermReviewWorkbench({ terms, filters, setFilter, dirty, revision, saving, stale, grepCountsAvailable, grepCounts, appliedListEpoch, addDirty, undoAll, saveAll, refresh, adopt, confirm, unconfirm, retire, markStale }: Props) {
  const [selectedSource, setSelectedSource] = useState<string | null>(null);
  const [sort, setSort] = useState<TermSort>({ field: "grep_count", direction: "desc" });
  const [scrollTarget, setScrollTarget] = useState<string | null>(null);
  const [scrollSequence, setScrollSequence] = useState(0);
  const [actionTab, setActionTab] = useState<ActionTab>("nlp");
  const [frozenSourceOrder, setFrozenSourceOrder] = useState<string[]>([]);
  const [viewIntentEpoch, setViewIntentEpoch] = useState(0);
  const [selectionAnnouncement, setSelectionAnnouncement] = useState("");
  const initializedOrder = useRef(false);
  const lastAppliedListEpoch = useRef(appliedListEpoch);
  const lastViewIntentEpoch = useRef(viewIntentEpoch);
  const materializeOnNextList = useRef(false);
  const dirtyBySource = useMemo(() => new Map(dirty.map((op) => [op.term, op])), [dirty]);
  const filteredRows = useMemo(() => {
    const rows: GridRow[] = terms
      .filter((term) => !filters.verdict || term.verdict === filters.verdict)
      // 未決衝突優先於舊 keep 值：它們尚不可確認，必須留在工作隊列供裁決。
      .filter((term) => term.open_conflict_count > 0 || filters.confirmation === "all" || (filters.confirmation === "confirmed" ? term.keep : !term.keep))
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
  }, [dirtyBySource, filters.confirmation, filters.verdict, terms]);
  const rowsWithCounts = useMemo(() => {
    return filteredRows.map((row) => ({ ...row, grepCount: grepCounts[row.serverRow.source] }));
  }, [filteredRows, grepCounts]);
  const sortedRows = useMemo(() => {
    return [...rowsWithCounts].sort((left, right) => {
        const field = sort.field;
        const order = field === "grep_count"
          ? (left.grepCount ?? -1) - (right.grepCount ?? -1)
         : compareValue(left.effectiveRow[field], right.effectiveRow[field]);
       const withSecondarySource = order || left.serverRow.source.localeCompare(right.serverRow.source, "zh-Hant");
       return sort.direction === "asc" ? withSecondarySource : -withSecondarySource;
      });
  }, [rowsWithCounts, sort]);
  const visibleRows = useMemo(() => {
    const rowBySource = new Map(rowsWithCounts.map((row) => [row.serverRow.source, row]));
    const ordered = frozenSourceOrder.flatMap((source) => {
      const row = rowBySource.get(source);
      return row ? [row] : [];
    });
    const orderedSources = new Set(frozenSourceOrder);
    return [...ordered, ...sortedRows.filter((row) => !orderedSources.has(row.serverRow.source))];
  }, [frozenSourceOrder, rowsWithCounts, sortedRows]);

  useEffect(() => {
    const receivedList = appliedListEpoch !== lastAppliedListEpoch.current;
    lastAppliedListEpoch.current = appliedListEpoch;
    const receivedViewIntent = viewIntentEpoch !== lastViewIntentEpoch.current;
    lastViewIntentEpoch.current = viewIntentEpoch;
    const shouldMaterialize = (!initializedOrder.current && receivedList)
      || receivedViewIntent
      || (receivedList && materializeOnNextList.current);
    if (shouldMaterialize) {
      initializedOrder.current = true;
      if (receivedList) materializeOnNextList.current = false;
      setFrozenSourceOrder(sortedRows.map((row) => row.serverRow.source));
      return;
    }
    if (receivedList) {
      setFrozenSourceOrder((previous) => {
        const currentSources = new Set(rowsWithCounts.map((row) => row.serverRow.source));
        const retained = previous.filter((source) => currentSources.has(source));
        const retainedSources = new Set(retained);
        return [...retained, ...sortedRows.filter((row) => !retainedSources.has(row.serverRow.source)).map((row) => row.serverRow.source)];
      });
    }
  }, [appliedListEpoch, rowsWithCounts, sortedRows, viewIntentEpoch]);

  useEffect(() => {
    if (!selectedSource || visibleRows.some((row) => row.serverRow.source === selectedSource)) return;
    setSelectedSource(null);
  }, [selectedSource, visibleRows]);

  const selected = selectedSource ? visibleRows.find((row) => row.serverRow.source === selectedSource) : undefined;

  function edit(source: string, patch: Omit<GlossaryDirtyOp, "term" | "prev">, prev: GlossaryTermRow) {
    addDirty({ term: source, prev, ...patch });
  }

  function changeFilter<K extends keyof GlossaryFilters>(key: K, value: GlossaryFilters[K]) {
    if (key === "status" || key === "search") materializeOnNextList.current = true;
    setViewIntentEpoch((epoch) => epoch + 1);
    setFilter(key, value);
  }

  function changeSort(nextSort: TermSort) {
    setViewIntentEpoch((epoch) => epoch + 1);
    setSort(nextSort);
  }

  function transferSelectionAfterSuccess(term: string) {
    const currentOrder = visibleRows.map((row) => row.serverRow.source);
    const index = currentOrder.indexOf(term);
    const nextSource = index < 0 ? undefined : currentOrder[(index + 1) % currentOrder.length];
    if (nextSource && nextSource !== term) {
      setSelectedSource(nextSource);
      setScrollTarget(nextSource);
      setScrollSequence((value) => value + 1);
      setSelectionAnnouncement(`已選取下一個可見詞「${nextSource}」。`);
    } else {
      setSelectedSource(null);
      setSelectionAnnouncement("無下一個可見詞，已清除選取。");
    }
  }

  async function runSelectedAction(term: string, action: (source: string) => Promise<boolean>) {
    if (await action(term)) transferSelectionAfterSuccess(term);
  }

  function retireSelected(term: string) {
    if (!window.confirm(`退役術語「${term}」？未儲存草稿將捨棄。`)) return;
    void runSelectedAction(term, retire);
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
        setFilter={changeFilter}
        sort={sort}
        setSort={changeSort}
        visibleCount={visibleRows.length}
        totalCount={terms.length}
        dirty={dirty}
        terms={terms}
        saving={saving}
        stale={stale}
        selected={selected?.serverRow}
        mutationBlocked={stale || saving || dirty.length > 0}
        onLocateDirty={locateDirty}
        onUndoAll={undoAll}
        onSaveAll={saveAll}
        onRefresh={refresh}
        onResolve={(term) => void runSelectedAction(term, adopt)}
        onConfirm={(term) => void runSelectedAction(term, confirm)}
        onUnconfirm={(term) => void runSelectedAction(term, unconfirm)}
        onRetire={retireSelected}
      />
      <EditableTermGrid rows={visibleRows} grepCountsAvailable={grepCountsAvailable} selectedSource={selectedSource} scrollTarget={scrollTarget} scrollSequence={scrollSequence} onSelectSource={setSelectedSource} onEdit={edit} />
      <div className="mt-3">
        <TermActionPanel
          term={selectedSource}
          revision={revision}
          editedFields={selectedFields}
          onApplied={refresh}
          mutationBlocked={stale || saving}
          onStale={markStale}
          actionTab={actionTab}
          onActionTabChange={setActionTab}
        />
      </div>
      <p className="sr-only" aria-live="polite" data-testid="glossary-selection-announcement">{selectionAnnouncement}</p>
    </div>
  );
}
