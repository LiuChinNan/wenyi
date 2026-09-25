// 規則建議說明卡：只讀投影；suggested 與 weak 的套用按鈕都只呼叫既有 assign。
import type { Character, SpeakerSuggestion } from "../types";
import { speakerDisplayLabel } from "./SpeakerCombobox";

interface Props {
  suggestion: SpeakerSuggestion;
  roster: Character[];
  onAssign: (source: string) => void;
}

const STATUS_COPY = {
  ambiguous: "規則衝突，請人工判斷",
  none: "規則未找到足夠證據",
} as const;

export function RuleSuggestion({ suggestion, roster, onAssign }: Props) {
  const isWeak = suggestion.status === "weak";
  const canAssign = (suggestion.status === "suggested" || isWeak) && suggestion.speaker !== null;
  const suggestedName = suggestion.speaker ? speakerDisplayLabel(suggestion.speaker, roster) : null;
  const abstentionCopy = suggestion.status === "ambiguous" ? STATUS_COPY.ambiguous : STATUS_COPY.none;

  return (
    <section
      className={[
        "mt-3 rounded border p-2 text-sm",
        isWeak
          ? "border-dashed border-ink/35 bg-ink/[0.03]"
          : canAssign
            ? "border-violet-300 bg-violet-50"
            : "border-amber-300 bg-amber-50",
      ].join(" ")}
      aria-label={`段 ${suggestion.segment} 規則建議`}
      data-testid={`rule-suggestion-${suggestion.segment}`}
      data-status={suggestion.status}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium text-ink/80">規則建議</span>
        {canAssign ? (
          <>
            <span
              className={[
                "rounded px-1.5 py-0.5 text-xs font-medium",
                isWeak ? "bg-ink/15 text-ink/75" : "bg-violet-200 text-violet-950",
              ].join(" ")}
            >
              {isWeak ? "僅供參考" : "可套用"}
            </span>
            <button
              type="button"
              className={[
                "rounded border bg-white px-2 py-1 font-medium transition-colors",
                isWeak
                  ? "border-ink/40 text-ink/80 hover:bg-ink/[0.06]"
                  : "border-violet-500 text-violet-900 hover:bg-violet-50",
              ].join(" ")}
              onClick={(event) => {
                event.stopPropagation();
                onAssign(suggestion.speaker!);
              }}
              tabIndex={-1}
              data-testid={`rule-suggestion-assign-${suggestion.segment}`}
            >
              套用 {suggestedName}
            </button>
          </>
        ) : (
          <span className="rounded bg-amber-200 px-1.5 py-0.5 text-xs font-medium text-amber-950">
            {suggestion.status === "ambiguous" ? "有歧義" : "無建議"}
          </span>
        )}
        {!canAssign && <span className="text-amber-950">{abstentionCopy}</span>}
      </div>

      {suggestion.matched_cues.length > 0 && (
        <p className="mt-2 text-xs text-ink/75">
          命中 cue：{suggestion.matched_cues.map((cue) => <code key={cue} className="mr-1 rounded bg-white/80 px-1">{cue}</code>)}
        </p>
      )}
      <details className="mt-2 text-xs text-ink/70">
          <summary tabIndex={-1} className="cursor-pointer font-medium">查看確認錨點與排除項</summary>
        <div className="mt-1 space-y-1">
          <p>確認錨點：{suggestion.anchors.length ? suggestion.anchors.join("、") : "無"}</p>
          <p>碰撞／排除：{suggestion.colliding.length ? suggestion.colliding.map((source) => speakerDisplayLabel(source, roster)).join("、") : "無"}</p>
        </div>
      </details>
    </section>
  );
}
