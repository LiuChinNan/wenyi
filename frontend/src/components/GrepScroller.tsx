// 术语 grep 选集 scroller（铺）：按选中术语拉取命中位点（ch:seg:occ），
// 复选框多选，应用经 POST /api/v1/glossary/nlp-fix-apply（import_pack 回放），渲染 5 计数。
import { useEffect, useState } from "react";
import { ApiError, fetchOccurrences, submitNlpFixApply } from "../api";
import { genderToBackend } from "../gender-map";
import type { NlpFixApplyResult, NlpFixRow, OccurrenceRow } from "../types";
import { FixFieldSummary } from "./FixFieldSummary";
import { OccurrenceGrid, occurrenceSelectionKey } from "./OccurrenceGrid";

interface Props {
  term: string | null;
  revision: string;
  // 当前编辑字段（来自 grid dirty，用于组装 fix 行）
  editedFields: {
    target?: string;
    type?: string;
    subtype?: string;
    gender?: string;
    extra?: string;
    alias_to?: string;
    canonical?: boolean;
    // 当前术语的 keep 标记（列表数据），避免 import_pack 重置 keep（F1）
    keep?: boolean;
  };
  onApplied: (result: NlpFixApplyResult) => void;
  mutationBlocked: boolean;
  onStale: () => void;
  onOccurrenceCountChange: (count: number) => void;
}

export function GrepScroller({ term, revision, editedFields, onApplied, mutationBlocked, onStale, onOccurrenceCountChange }: Props) {
  const [occurrences, setOccurrences] = useState<OccurrenceRow[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [applying, setApplying] = useState(false);
  const [result, setResult] = useState<NlpFixApplyResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [noDb, setNoDb] = useState("");
  // 面板本地 subtype/extra（初值＝grid 值；term 切换时重置回 grid 值）
  const [panelSubtype, setPanelSubtype] = useState<string>(editedFields.subtype ?? "");
  const [panelExtra, setPanelExtra] = useState<string>(editedFields.extra ?? "");

  // term 变化时拉取命中位点（GET 只读）。
  useEffect(() => {
    let active = true;
    setSelected(new Set());
    setResult(null);
    setError(null);
    setNoDb("");
    setPanelSubtype(editedFields.subtype ?? "");
    setPanelExtra(editedFields.extra ?? "");
    onOccurrenceCountChange(0);
    if (!term) {
      setOccurrences([]);
      return () => {
        active = false;
      };
    }
    fetchOccurrences(term)
      .then((p) => {
        if (!active) return;
        setOccurrences(p.occurrences);
        onOccurrenceCountChange(p.occurrences.length);
      })
      .catch((e) => {
        if (active) setError(String(e));
      });
    return () => {
      active = false;
    };
  }, [onOccurrenceCountChange, term]);

  function toggle(idx: string) {
    if (!term) return;
    const key = occurrenceSelectionKey(term, idx);
    setSelected((s) => {
      const next = new Set(s);
      if (next.has(key)) {
        next.delete(key);
      } else {
        next.add(key);
      }
      return next;
    });
  }

  function selectAll() {
    if (!term) return;
    setSelected(new Set(occurrences.map((occurrence) => occurrenceSelectionKey(term, occurrence.index))));
  }

  function deselectAll() {
    setSelected(new Set());
  }

  const selectedIndexes = term
    ? occurrences.filter((occurrence) => selected.has(occurrenceSelectionKey(term, occurrence.index))).map((occurrence) => occurrence.index)
    : [];

  // 应用选集：组装 NlpFixRow（term + idx + 编辑字段），调 nlp-fix-apply。
  async function handleApply() {
    if (!term || selectedIndexes.length === 0 || mutationBlocked) return;
    setApplying(true);
    setError(null);
    try {
      const rows: NlpFixRow[] = selectedIndexes.map((idx) => ({
        term,
        idx,
        target: editedFields.target,
        type: editedFields.type,
        // 面板本地值覆写 grid dirty（仅作用于本次应用）
        subtype: panelSubtype,
        // F4：提交边界把前端 enum（male/female/unknown）映射为后端值域（男/女/未知）
        gender: genderToBackend(editedFields.gender),
        extra: panelExtra,
        alias_to: editedFields.alias_to,
        canonical: editedFields.canonical,
        no_db: noDb,
        // F1：带上当前术语的 keep 标记，避免 import_pack 把已 keep 术语重置为 0
        keep: editedFields.keep,
      }));
      const res = await submitNlpFixApply(rows, revision);
      setResult(res);
      onApplied(res);
      setSelected(new Set());
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) onStale();
      setError(String(e));
    } finally {
      setApplying(false);
    }
  }

  if (!term) {
    return (
      <section className="rounded border border-ink/10 p-3" data-testid="grep-scroller">
        <h2 className="text-base font-semibold">选集铺设（scroller）</h2>
        <p className="text-sm text-ink/60">请在上方术语列表点击一个术语，查看其 grep 命中位点。</p>
      </section>
    );
  }

  return (
    <section className="rounded border border-ink/10 p-3" data-testid="grep-scroller">
      <h2 className="text-base font-semibold">选集铺设（scroller）</h2>
      <p className="text-sm text-ink/60">
        术语「{term}」共 {occurrences.length} 处命中，勾选后应用。
      </p>
      {error && (
        <div className="mt-2 rounded bg-red-100 px-3 py-2 text-sm text-red-700" data-testid="grep-scroller-error">
          {error}
        </div>
      )}
      <FixFieldSummary
        target={editedFields.target}
        type={editedFields.type}
        gender={editedFields.gender}
        noDb={noDb}
        onNoDbChange={setNoDb}
        subtype={panelSubtype}
        extra={panelExtra}
        onSubtypeChange={setPanelSubtype}
        onExtraChange={setPanelExtra}
      />
      <OccurrenceGrid term={term} occurrences={occurrences} selected={selected} onToggle={toggle} onSelectAll={selectAll} onDeselectAll={deselectAll} />
      <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
        <button type="button" onClick={selectAll} disabled={occurrences.length === 0 || mutationBlocked} className="rounded border border-ink/20 px-3 py-1 disabled:opacity-50" data-testid="grep-select-all">
          全选当前结果（{occurrences.length}）
        </button>
        <button type="button" onClick={deselectAll} disabled={selectedIndexes.length === 0 || mutationBlocked} className="rounded border border-ink/20 px-3 py-1 disabled:opacity-50" data-testid="grep-deselect-all">
          取消全选
        </button>
        <button
          type="button"
          onClick={handleApply}
          disabled={applying || mutationBlocked || selectedIndexes.length === 0}
          className="rounded bg-accent px-3 py-1 text-white disabled:opacity-50"
          data-testid="grep-apply"
        >
          {applying ? "应用中…" : `应用到已选（${selectedIndexes.length}）`}
        </button>
        {result && (
          <span className="text-ink/70" data-testid="grep-result">
            已应用：upserted {result.upserted} / NER {result.ner_applied} / no_db {result.no_db_claims} / 冲突 {result.collisions} / 跳过 {result.skipped}
          </span>
        )}
      </div>
    </section>
  );
}
