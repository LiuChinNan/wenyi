// 术语审校原生表格：source 是排序、草稿、焦点与滚动的唯一身份键。
import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
import {
  GENDER_OPTIONS,
  TERM_TYPE_PRIMARY_ORDER,
  isGlossaryTypeValid,
  getSubtypeOptions,
  getExtraOptions,
  computeDistinctSubtype,
  computeDistinctExtra,
} from "../types";
import type { GlossaryDirtyOp, GlossaryTermRow } from "../types";
import { ComboboxInput } from "./ComboboxInput";

export interface EffectiveTermRow extends GlossaryTermRow {
  extra: string;
  alias_to: string;
  canonical: boolean;
}

export interface GridRow {
  serverRow: GlossaryTermRow;
  effectiveRow: EffectiveTermRow;
  dirtyOp?: GlossaryDirtyOp;
  grepCount?: number;
}

interface Props {
  rows: GridRow[];
  grepCountsAvailable: boolean;
  selectedSource: string | null;
  scrollTarget: string | null;
  scrollSequence: number;
  mutationBlocked: boolean;
  onSelectSource: (source: string) => void;
  onRetire: (source: string) => void;
  onEdit: (source: string, patch: Omit<GlossaryDirtyOp, "term" | "prev">, prev: GlossaryTermRow) => void;
}

const inputCls = "w-full min-w-[8rem] rounded border border-ink/20 bg-white px-2 py-1 text-sm";

export function EditableTermGrid({ rows, grepCountsAvailable, selectedSource, scrollTarget, scrollSequence, mutationBlocked, onSelectSource, onRetire, onEdit }: Props) {
  const scrollerRef = useRef<HTMLDivElement>(null);
  const rowRefs = useRef(new Map<string, HTMLTableRowElement>());

  // 動態 DISTINCT：從已載 term 表 client-side 計算（零後端新增）。
  const subtypeInput = rows.map((r) => ({ type: r.effectiveRow.type, type_secondary: r.effectiveRow.type_secondary }));
  const extraInput = rows.map((r) => ({ type: r.effectiveRow.type, extra: r.effectiveRow.extra }));
  const subtypeDistinct = computeDistinctSubtype(subtypeInput);
  const extraDistinct = computeDistinctExtra(extraInput);

  useEffect(() => {
    if (!scrollTarget) return;
    const row = rowRefs.current.get(scrollTarget);
    const scroller = scrollerRef.current;
    if (!row || !scroller) return;
    const top = Math.max(0, row.offsetTop - scroller.clientHeight / 2 + row.clientHeight / 2);
    if (typeof scroller.scrollTo === "function") scroller.scrollTo({ top });
    else scroller.scrollTop = top;
    row.focus({ preventScroll: true });
  }, [scrollSequence, scrollTarget]);

  return (
    <section className="mt-3" data-testid="glossary-grid">
      <div ref={scrollerRef} className="max-h-[30vh] overflow-auto rounded border border-ink/15 bg-white" aria-label="可编辑术语表">
        <table className="min-w-max border-separate border-spacing-0 text-left text-sm">
          <thead className="sticky top-0 z-10 bg-paper text-xs text-ink/60">
            <tr>
              <Header className="sticky left-0 z-20 bg-paper">源词</Header>
              <Header>译法</Header><Header>类型</Header><Header>子类型</Header><Header>性别</Header>
              <Header>extra</Header><Header>alias_to</Header><Header>master</Header><Header>保留</Header>
               <Header>读音</Header><Header>备注</Header><Header>判定</Header><Header>原因</Header><Header>操作</Header>
              <Header className={`text-right ${grepCountsAvailable ? "" : "text-ink/35"}`} title={grepCountsAvailable ? undefined : "trans-novel glossary export <input>"}>命中</Header><Header>状态</Header><Header>别名</Header><Header>首章</Header><Header>来源</Header>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ serverRow, effectiveRow, dirtyOp, grepCount }) => {
              const selected = serverRow.source === selectedSource;
              const edit = (patch: Omit<GlossaryDirtyOp, "term" | "prev">) => onEdit(serverRow.source, patch, serverRow);
              return (
                <tr
                  key={serverRow.source}
                  ref={(element) => {
                    if (element) rowRefs.current.set(serverRow.source, element);
                    else rowRefs.current.delete(serverRow.source);
                  }}
                  tabIndex={0}
                  onClick={() => onSelectSource(serverRow.source)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") onSelectSource(serverRow.source);
                  }}
                  className={`outline-none ${selected ? "bg-accent/10" : ""} ${dirtyOp ? "bg-amber-50" : ""}`}
                  data-testid={`glossary-row-${serverRow.source}`}
                >
                  <td className="sticky left-0 z-[1] border-b border-r border-ink/10 bg-inherit px-3 py-2 font-medium">
                    <div className="flex max-w-[14rem] items-center gap-2">
                      {dirtyOp && <span className="h-2 w-2 shrink-0 rounded-full bg-accent" aria-label="有未保存改动" />}
                      <span className="truncate" title={serverRow.source}>{serverRow.source}</span>
                    </div>
                  </td>
                  <EditableText testId={`glossary-target-${serverRow.source}`} value={effectiveRow.target} onCommit={(target) => edit({ target })} />
                  <td className="border-b border-ink/10 px-2 py-1"><select key={effectiveRow.type} defaultValue={isGlossaryTypeValid(effectiveRow.type) ? effectiveRow.type : ""} onBlur={(event) => {
                    const type = event.target.value;
                    if (type !== (isGlossaryTypeValid(effectiveRow.type) ? effectiveRow.type : "")) edit({ type });
                  }} className={inputCls} data-testid={`glossary-type-${serverRow.source}`}>
                    {!isGlossaryTypeValid(effectiveRow.type) && <option value="">（选择类型）</option>}
                    {TERM_TYPE_PRIMARY_ORDER.map((type) => <option key={type} value={type}>{type}</option>)}
                  </select></td>
                  <td className="border-b border-ink/10 px-2 py-1">
                    <ComboboxInput
                      testId={`glossary-subtype-${serverRow.source}`}
                      value={effectiveRow.type_secondary}
                      options={[
                        ...getSubtypeOptions(effectiveRow.type).map((v) => ({ value: v, label: v })),
                        ...(subtypeDistinct[effectiveRow.type] ?? [])
                          .filter((v) => !getSubtypeOptions(effectiveRow.type).includes(v))
                          .map((v) => ({ value: v, label: v })),
                      ]}
                      onCommit={(subtype) => edit({ subtype })}
                      ariaLabel={`子類型 ${serverRow.source}`}
                    />
                  </td>
                  <td className="border-b border-ink/10 px-2 py-1"><select key={effectiveRow.gender} defaultValue={GENDER_OPTIONS.includes(effectiveRow.gender) ? effectiveRow.gender : "unknown"} onBlur={(event) => {
                    const gender = event.target.value;
                    if (gender !== (GENDER_OPTIONS.includes(effectiveRow.gender) ? effectiveRow.gender : "unknown")) edit({ gender });
                  }} className={inputCls} data-testid={`glossary-gender-${serverRow.source}`}>
                    {GENDER_OPTIONS.map((gender) => <option key={gender} value={gender}>{gender}</option>)}
                  </select></td>
                  <td className="border-b border-ink/10 px-2 py-1">
                    <ComboboxInput
                      testId={`glossary-extra-${serverRow.source}`}
                      value={effectiveRow.extra}
                      options={[
                        ...getExtraOptions(effectiveRow.type),
                        ...(extraDistinct[effectiveRow.type] ?? [])
                          .filter((v) => !getExtraOptions(effectiveRow.type).some((o) => o.value === v))
                          .map((v) => ({ value: v, label: v })),
                      ]}
                      onCommit={(extra) => edit({ extra })}
                      ariaLabel={`extra ${serverRow.source}`}
                    />
                  </td>
                  <EditableText testId={`glossary-alias-to-${serverRow.source}`} value={effectiveRow.alias_to} onCommit={(alias_to) => edit({ alias_to, ...(alias_to ? { canonical: false } : {}) })} />
                  <td className="border-b border-ink/10 px-2 py-1 text-center"><input type="checkbox" checked={effectiveRow.canonical} onChange={(event) => edit({ canonical: event.target.checked, ...(event.target.checked ? { alias_to: "" } : {}) })} data-testid={`glossary-canonical-${serverRow.source}`} /></td>
                  <ReadOnly value={effectiveRow.keep ? "是" : "否"} testId={`glossary-keep-${serverRow.source}`} />
                  <ReadOnly value={effectiveRow.reading || "—"} />
                  <EditableText testId={`glossary-note-${serverRow.source}`} value={effectiveRow.note} onCommit={(note) => edit({ note })} />
                  <ReadOnly value={effectiveRow.verdict} testId={`glossary-verdict-${serverRow.source}`} />
                   <ReadOnly value={effectiveRow.reason || "—"} testId={`glossary-reason-${serverRow.source}`} wide />
                   <td className="border-b border-ink/10 px-2 py-1"><button type="button" onClick={(event) => {
                     event.stopPropagation();
                     if (window.confirm(`退役术语「${serverRow.source}」？`)) onRetire(serverRow.source);
                   }} disabled={mutationBlocked} className="rounded border border-red-300 px-2 py-1 text-xs text-red-700 disabled:opacity-50" data-testid={`glossary-retire-${serverRow.source}`}>退役</button></td>
                   <td className={`border-b border-ink/10 px-3 py-2 text-right tabular-nums ${grepCountsAvailable ? "" : "bg-ink/[0.03] text-ink/35"}`} title={grepCountsAvailable ? undefined : "trans-novel glossary export <input>"} data-testid={`glossary-grep-count-${serverRow.source}`}>{grepCountsAvailable ? (grepCount ?? "—") : "—"}</td>
                  <ReadOnly value={effectiveRow.status} testId={`glossary-status-${serverRow.source}`} />
                  <ReadOnly value={effectiveRow.aliases.join("、") || "—"} wide />
                  <ReadOnly value={effectiveRow.first_chapter === null ? "—" : String(effectiveRow.first_chapter)} />
                  <ReadOnly value={effectiveRow.provenance || "—"} />
                </tr>
              );
            })}
            {rows.length === 0 && <tr><td colSpan={19} className="px-4 py-6 text-center text-ink/50">无匹配术语</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Header({ children, className = "", title }: { children: ReactNode; className?: string; title?: string }) {
  return <th scope="col" className={`whitespace-nowrap border-b border-r border-ink/15 px-3 py-2 font-medium ${className}`} title={title}>{children}</th>;
}

function EditableText({ testId, value, onCommit }: { testId: string; value: string; onCommit: (value: string) => void }) {
  return <td className="border-b border-ink/10 px-2 py-1"><input key={value} defaultValue={value} onBlur={(event) => {
    if (event.target.value !== value) onCommit(event.target.value);
  }} className={inputCls} data-testid={testId} /></td>;
}

function ReadOnly({ value, testId, wide = false }: { value: string; testId?: string; wide?: boolean }) {
  return <td className={`max-w-[16rem] border-b border-ink/10 px-3 py-2 ${wide ? "min-w-[12rem]" : ""}`}><span className="block truncate" title={value} data-testid={testId}>{value}</span></td>;
}
