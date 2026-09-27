// nlp-fix 命中表：单一 HV scroller，选择键由当前 source 与 occurrence.index 共同组成。
import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
import type { OccurrenceRow } from "../types";

interface Props {
  term: string;
  occurrences: OccurrenceRow[];
  selected: Set<string>;
  onToggle: (index: string) => void;
  onSelectAll: () => void;
  onDeselectAll: () => void;
}

export function occurrenceSelectionKey(term: string, index: string): string {
  return `${term}\u0000${index}`;
}

export function OccurrenceGrid({ term, occurrences, selected, onToggle, onSelectAll, onDeselectAll }: Props) {
  const headerCheckbox = useRef<HTMLInputElement>(null);
  const selectedCount = occurrences.filter((occurrence) => selected.has(occurrenceSelectionKey(term, occurrence.index))).length;
  const allSelected = occurrences.length > 0 && selectedCount === occurrences.length;
  const indeterminate = selectedCount > 0 && !allSelected;

  useEffect(() => {
    if (headerCheckbox.current) headerCheckbox.current.indeterminate = indeterminate;
  }, [indeterminate]);

  return (
    <div className="mt-2 max-h-[27vh] overflow-auto rounded border border-ink/15" data-testid="occurrence-grid">
      <table className="min-w-max border-separate border-spacing-0 text-left text-sm">
        <thead className="sticky top-0 z-10 bg-paper text-xs text-ink/60">
          <tr>
            <th scope="col" className="border-b border-r border-ink/15 px-3 py-2 text-center">
              <input
                ref={headerCheckbox}
                type="checkbox"
                checked={allSelected}
                onChange={() => (allSelected ? onDeselectAll() : onSelectAll())}
                disabled={occurrences.length === 0}
                aria-label="全选当前结果"
                data-testid="grep-select-all-checkbox"
              />
            </th>
            <Header>ch:seg:occ</Header><Header>原文/譯文</Header><Header>状态/结果</Header>
          </tr>
        </thead>
        <tbody>
          {occurrences.map((occurrence) => {
            const selectedKey = occurrenceSelectionKey(term, occurrence.index);
            return (
              <tr key={occurrence.index} data-testid={`grep-row-${occurrence.index}`}>
                <td className="border-b border-r border-ink/10 px-3 py-2 text-center">
                  <input type="checkbox" checked={selected.has(selectedKey)} onChange={() => onToggle(occurrence.index)} data-testid={`grep-check-${occurrence.index}`} />
                </td>
                <td className="whitespace-nowrap border-b border-r border-ink/10 px-3 py-2 font-mono text-xs text-ink/60">{occurrence.index}</td>
                <td className="min-w-[18rem] border-b border-r border-ink/10 px-3 py-2">
                  {/* R4 雙行堆疊：原文行（surface + snippet，日文）+ 譯文行（段譯文，繁中）。 */}
                  <div lang="ja" className="whitespace-pre-wrap">
                    <span className="font-medium text-ink/80">{occurrence.surface}</span>
                    <span className="ml-2 text-ink/50">…{occurrence.snippet}…</span>
                  </div>
                  <div lang="zh-tw" className="whitespace-pre-wrap text-ink/70">
                    {occurrence.target ?? "—"}
                  </div>
                </td>
                <td className="border-b border-ink/10 px-3 py-2 text-ink/50" title="接口仅返回批量结果，不返回逐行状态">—</td>
              </tr>
            );
          })}
          {occurrences.length === 0 && <tr><td colSpan={4} className="px-4 py-6 text-center text-ink/50">无命中位点。</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

function Header({ children }: { children: ReactNode }) {
  return <th scope="col" className="whitespace-nowrap border-b border-r border-ink/15 px-3 py-2 font-medium">{children}</th>;
}
