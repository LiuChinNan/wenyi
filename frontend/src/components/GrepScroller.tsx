// 术语 grep 选集 scroller（铺）：按选中术语拉取命中位点（ch:seg:occ），
// 复选框多选，应用经 POST /api/v1/glossary/nlp-fix-apply（import_pack 回放），渲染 5 计数。
import { useEffect, useState } from "react";
import { fetchOccurrences, submitNlpFixApply } from "../api";
import { genderToBackend } from "../gender-map";
import type { NlpFixApplyResult, NlpFixRow, OccurrenceRow } from "../types";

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
}

export function GrepScroller({ term, revision, editedFields, onApplied }: Props) {
  const [occurrences, setOccurrences] = useState<OccurrenceRow[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [applying, setApplying] = useState(false);
  const [result, setResult] = useState<NlpFixApplyResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  // term 变化时拉取命中位点（GET 只读）。
  useEffect(() => {
    setSelected(new Set());
    setResult(null);
    setError(null);
    if (!term) {
      setOccurrences([]);
      return;
    }
    fetchOccurrences(term)
      .then((p) => setOccurrences(p.occurrences))
      .catch((e) => setError(String(e)));
  }, [term]);

  function toggle(idx: string) {
    setSelected((s) => {
      const next = new Set(s);
      if (next.has(idx)) {
        next.delete(idx);
      } else {
        next.add(idx);
      }
      return next;
    });
  }

  // 应用选集：组装 NlpFixRow（term + idx + 编辑字段），调 nlp-fix-apply。
  async function handleApply() {
    if (!term || selected.size === 0) return;
    setApplying(true);
    setError(null);
    try {
      const rows: NlpFixRow[] = [...selected].map((idx) => ({
        term,
        idx,
        target: editedFields.target,
        type: editedFields.type,
        subtype: editedFields.subtype,
        // F4：提交边界把前端 enum（male/female/unknown）映射为后端值域（男/女/未知）
        gender: genderToBackend(editedFields.gender),
        extra: editedFields.extra,
        alias_to: editedFields.alias_to,
        canonical: editedFields.canonical,
        // F1：带上当前术语的 keep 标记，避免 import_pack 把已 keep 术语重置为 0
        keep: editedFields.keep,
      }));
      const res = await submitNlpFixApply(rows, revision);
      setResult(res);
      onApplied(res);
      setSelected(new Set());
    } catch (e) {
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
      <div className="mt-2 max-h-64 space-y-1 overflow-y-auto">
        {occurrences.map((o) => (
          <label key={o.index} className="flex items-start gap-2 text-sm" data-testid={`grep-row-${o.index}`}>
            <input
              type="checkbox"
              checked={selected.has(o.index)}
              onChange={() => toggle(o.index)}
              data-testid={`grep-check-${o.index}`}
            />
            <span className="font-mono text-xs text-ink/60">{o.index}</span>
            <span className="text-ink/80">{o.surface}</span>
            <span className="text-ink/50">…{o.snippet}…</span>
          </label>
        ))}
        {occurrences.length === 0 && (
          <p className="text-sm text-ink/50">无命中位点。</p>
        )}
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
        <button
          type="button"
          onClick={handleApply}
          disabled={applying || selected.size === 0}
          className="rounded bg-accent px-3 py-1 text-white disabled:opacity-50"
          data-testid="grep-apply"
        >
          {applying ? "应用中…" : `应用选集（${selected.size}）`}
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
