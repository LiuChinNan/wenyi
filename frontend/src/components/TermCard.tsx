// LEGACY card：主入口已改为 EditableTermGrid；isGlossaryTypeValid 仍是 grid/toolpanel 共用校验。
import {
  GENDER_OPTIONS,
  TERM_TYPE_PRIMARY_ORDER,
  isGlossaryTypeValid,
  getSubtypeOptions,
  getExtraOptions,
} from "../types";
import type { GlossaryDirtyOp, GlossaryTermRow } from "../types";
import { ComboboxInput } from "./ComboboxInput";

interface Props {
  row: GlossaryTermRow;
  dirtyOp?: GlossaryDirtyOp;
  addDirty: (op: GlossaryDirtyOp) => void;
  undoDirty: (term: string) => void;
  onSelectTerm?: (term: string) => void;
  readOnly?: boolean;
  className?: string;
}

// LEGACY re-export：旧独立调用方仍可从 TermCard 导入，SSOT 在 types.ts。
export { isGlossaryTypeValid } from "../types";

const inputCls = "rounded border border-ink/20 bg-white px-2 py-1 text-sm";
const selectCls = "rounded border border-ink/20 bg-white px-2 py-1 text-sm";

export function TermCard({
  row,
  dirtyOp,
  addDirty,
  undoDirty,
  onSelectTerm,
  readOnly = false,
  className = "",
}: Props) {
  const effTarget = dirtyOp?.target ?? row.target;
  const effType = dirtyOp?.type ?? row.type;
  const effSubtype = dirtyOp?.subtype ?? row.type_secondary;
  const effGender = dirtyOp?.gender ?? row.gender;
  const effExtra = dirtyOp?.extra ?? "";
  const effAliasTo = dirtyOp?.alias_to ?? "";
  const effCanonical = dirtyOp?.canonical ?? false;

  return (
    <article
      className={`rounded border bg-white p-4 shadow-sm ${
        dirtyOp ? "border-accent/60 ring-1 ring-accent/15" : "border-ink/10"
      } ${className}`}
      data-testid={`glossary-row-${row.source}`}
    >
      <div className="mb-4 flex items-start justify-between gap-3 border-b border-ink/10 pb-3">
        <div>
          <p className="text-xs font-medium tracking-wide text-ink/50">源词</p>
          <h2 className="mt-1 text-xl font-semibold text-ink">{row.source}</h2>
        </div>
        {onSelectTerm && (
          <button
            type="button"
            onClick={() => onSelectTerm(row.source)}
            className="rounded border border-accent/30 px-2 py-1 text-xs text-accent ui-hover-surface"
            data-testid={`glossary-select-${row.source}`}
          >
            {readOnly ? "审查此词" : "查看命中"}
          </button>
        )}
      </div>

      {readOnly ? (
        <div className="grid gap-3 text-sm">
          <ReadOnlyField label="译法" value={effTarget || "—"} />
          <ReadOnlyField label="类型" value={effType || "—"} />
          <ReadOnlyField label="子类型" value={effSubtype || "—"} />
          <ReadOnlyField label="性别" value={effGender || "—"} />
          <ReadOnlyField label="判定" value={row.verdict} testId={`glossary-verdict-${row.source}`} />
          <ReadOnlyField label="状态" value={row.status} testId={`glossary-status-${row.source}`} />
        </div>
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            <label className="flex flex-col gap-1 sm:col-span-2 xl:col-span-1">
              <span className="text-xs font-medium text-ink/50">译法</span>
              <input
                value={effTarget}
                onChange={(e) => addDirty({ term: row.source, target: e.target.value, prev: row })}
                className={inputCls}
                data-testid={`glossary-target-${row.source}`}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-xs font-medium text-ink/50">类型</span>
              <select
                value={isGlossaryTypeValid(effType) ? effType : ""}
                onChange={(e) => addDirty({ term: row.source, type: e.target.value, prev: row })}
                className={selectCls}
                data-testid={`glossary-type-${row.source}`}
              >
                {!isGlossaryTypeValid(effType) && <option value="">（选择类型）</option>}
                {TERM_TYPE_PRIMARY_ORDER.map((type) => (
                  <option key={type} value={type}>
                    {type}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-xs font-medium text-ink/50">子类型</span>
              <ComboboxInput
                testId={`glossary-subtype-${row.source}`}
                value={effSubtype}
                options={getSubtypeOptions(effType).map((v) => ({ value: v, label: v }))}
                onCommit={(subtype) => addDirty({ term: row.source, subtype, prev: row })}
                ariaLabel={`子類型 ${row.source}`}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-xs font-medium text-ink/50">性别</span>
              <select
                value={GENDER_OPTIONS.includes(effGender) ? effGender : "unknown"}
                onChange={(e) => addDirty({ term: row.source, gender: e.target.value, prev: row })}
                className={selectCls}
                data-testid={`glossary-gender-${row.source}`}
              >
                {GENDER_OPTIONS.map((gender) => (
                  <option key={gender} value={gender}>
                    {gender}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 sm:col-span-2 xl:col-span-1">
              <span className="text-xs font-medium text-ink/50">extra</span>
              <ComboboxInput
                testId={`glossary-extra-${row.source}`}
                value={effExtra}
                options={getExtraOptions(effType)}
                onCommit={(extra) => addDirty({ term: row.source, extra, prev: row })}
                ariaLabel={`extra ${row.source}`}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-xs font-medium text-ink/50">挂靠 master（alias_to）</span>
              <input
                value={effAliasTo}
                onChange={(e) =>
                  addDirty({
                    term: row.source,
                    alias_to: e.target.value,
                    // 互斥：填寫即退勾提升
                    ...(e.target.value ? { canonical: false } : {}),
                    prev: row,
                  })
                }
                className={inputCls}
                data-testid={`glossary-alias-to-${row.source}`}
              />
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={effCanonical}
                onChange={(e) =>
                  addDirty({
                    term: row.source,
                    canonical: e.target.checked,
                    // 互斥：勾選提升即清空 alias_to
                    ...(e.target.checked ? { alias_to: "" } : {}),
                    prev: row,
                  })
                }
                data-testid={`glossary-canonical-${row.source}`}
              />
              <span className="text-xs font-medium text-ink/50">提升为 master</span>
            </label>
          </div>

          <div className="mt-5 grid gap-x-4 gap-y-3 border-t border-ink/10 pt-4 text-sm sm:grid-cols-2 xl:grid-cols-3">
            <ReadOnlyField label="判定" value={row.verdict} testId={`glossary-verdict-${row.source}`} />
            <ReadOnlyField label="原因" value={row.reason || "—"} testId={`glossary-reason-${row.source}`} />
            <ReadOnlyField
              label="保留"
              value={row.keep ? "是" : "否"}
              testId={`glossary-keep-${row.source}`}
              accent={row.keep}
            />
            <ReadOnlyField label="状态" value={row.status} testId={`glossary-status-${row.source}`} />
            <ReadOnlyField label="别名" value={row.aliases.join("、") || "—"} />
            <ReadOnlyField label="原备注" value={row.note || "—"} />
          </div>
        </>
      )}

      {!readOnly && dirtyOp && (
        <div className="mt-4 border-t border-accent/20 pt-3">
          <button
            type="button"
            onClick={() => undoDirty(row.source)}
            className="text-xs text-accent underline"
            data-testid={`glossary-undo-one-${row.source}`}
          >
            撤销此词改动
          </button>
        </div>
      )}
    </article>
  );
}

function ReadOnlyField({
  label,
  value,
  testId,
  accent = false,
}: {
  label: string;
  value: string;
  testId?: string;
  accent?: boolean;
}) {
  return (
    <div className="min-w-0">
      <p className="text-xs font-medium text-ink/50">{label}</p>
      <p className={`mt-1 break-words ${accent ? "text-accent" : "text-ink/80"}`} data-testid={testId}>
        {value}
      </p>
    </div>
  );
}
