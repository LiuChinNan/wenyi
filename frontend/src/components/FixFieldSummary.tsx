// nlp-fix 专属字段摘要：no_db 只属于 /nlp-fix-apply，绝不进入 glossary/fix 草稿。
import { getExtraOptions, getSubtypeOptions } from "../types";
import { ComboboxInput } from "./ComboboxInput";

interface Props {
  target?: string;
  type?: string;
  gender?: string;
  noDb: string;
  onNoDbChange: (value: string) => void;
  subtype?: string;
  extra?: string;
  onSubtypeChange: (value: string) => void;
  onExtraChange: (value: string) => void;
}

export function FixFieldSummary({ target, type, gender, noDb, onNoDbChange, subtype, extra, onSubtypeChange, onExtraChange }: Props) {
  return (
    <section className="mt-2 rounded border border-ink/10 bg-ink/[0.02] px-3 py-2 text-xs text-ink/60" data-testid="fix-field-summary">
      <span>本次写入：译法 {target || "—"} / 类型 {type || "—"} / 性别 {gender || "—"}</span>
      <label className="ml-3 inline-flex items-center gap-1 text-ink/80">
        <input
          type="checkbox"
          checked={noDb === "1"}
          onChange={(event) => onNoDbChange(event.target.checked ? "1" : "")}
          data-testid="grep-no-db"
        />
        no_db
      </label>
      <label className="ml-3 inline-flex items-center gap-1">
        <span className="text-ink/80">子類型</span>
        <ComboboxInput
          testId="grep-subtype"
          value={subtype ?? ""}
          options={getSubtypeOptions(type ?? "").map((v) => ({ value: v, label: v }))}
          onCommit={onSubtypeChange}
          ariaLabel="子類型"
        />
      </label>
      <label className="ml-3 inline-flex items-center gap-1">
        <span className="text-ink/80">extra</span>
        <ComboboxInput
          testId="grep-extra"
          value={extra ?? ""}
          options={getExtraOptions(type ?? "")}
          onCommit={onExtraChange}
          ariaLabel="extra"
        />
      </label>
    </section>
  );
}
