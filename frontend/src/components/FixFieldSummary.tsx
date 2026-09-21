// nlp-fix 专属字段摘要：no_db 只属于 /nlp-fix-apply，绝不进入 glossary/fix 草稿。
interface Props {
  target?: string;
  type?: string;
  gender?: string;
  noDb: string;
  onNoDbChange: (value: string) => void;
}

export function FixFieldSummary({ target, type, gender, noDb, onNoDbChange }: Props) {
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
    </section>
  );
}
