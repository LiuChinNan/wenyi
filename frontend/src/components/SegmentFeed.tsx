// 章节正文阅读流：所有段落持续可见（筛选只高亮不隐藏）。
// 对话行内嵌说话人 combobox + 状态 chip + 置信度条 + 脏标记；旁白行无槽。
import { useEffect, useRef } from "react";
import { isDialogue, isPending, matchesFilters, pendingMarkers } from "../hooks/useSpeechReview";
import type { Filters } from "../hooks/useSpeechReview";
import type { Character, DirtyOp, Segment, SpeakerSuggestion } from "../types";
import { RuleSuggestion } from "./RuleSuggestion";
import { SpeakerCombobox } from "./SpeakerCombobox";

interface Props {
  segments: Segment[];
  roster: Character[];
  filters: Filters;
  dirty: DirtyOp[];
  focusedIndex: number | null;
  onPreview: (source: string | null) => void;
  onAssign: (segIndex: number, source: string) => void;
  onMarkNarration: (segIndex: number) => void;
  onConfirm: (segIndex: number) => void;
  onFocus: (index: number | null) => void;
  // 批量 TERM 指派（R1-R5）
  bulkTerm: string;
  showFull: boolean;
  // R8b：App 派生的可見命中集（勾選跳過已確認時已過濾 confirmed 段）
  visibleHits: number[];
  selected: Set<number>;
  onToggleSelect: (index: number) => void;
  suggestions: Record<number, SpeakerSuggestion>;
}

const STATUS_LABEL: Record<string, string> = {
  auto: "自动",
  unresolved: "未定",
  confirmed: "已确认",
  mixed: "混合",
};

function ConfidenceBar({ conf }: { conf: number }) {
  const pct = Math.max(0, Math.min(1, conf)) * 100;
  return (
    <div className="h-1 w-20 rounded bg-ink/10" data-testid="conf-bar">
      <div className="h-full rounded bg-accent" style={{ width: `${pct}%` }} />
    </div>
  );
}

// 性别值域归一化：male/男/m/man/boy → male；female/女/f/woman/girl → female；其余 → unknown
function normalizeGender(g: string | undefined): "male" | "female" | "unknown" {
  if (!g) return "unknown";
  const v = g.trim().toLowerCase();
  if (["male", "男", "m", "man", "boy"].includes(v)) return "male";
  if (["female", "女", "f", "woman", "girl"].includes(v)) return "female";
  return "unknown";
}

// 有效说话人：dirty 覆写优先（assign 取 op.speaker；narration 取 null；confirm 取 seg.meta.speaker），否则 seg.meta.speaker
export function effectiveSpeaker(seg: Segment, dirty: DirtyOp[]): string | null {
  const d = dirty.find((x) => x.segment_index === seg.index);
  if (d) {
    if (d.action === "narration") return null;
    if (d.action === "assign" && d.speaker !== undefined) return d.speaker;
    // confirm → 保留原 meta.speaker
  }
  return typeof seg.meta?.speaker === "string" ? seg.meta.speaker : null;
}

// 从 roster 查性别
function genderOf(speaker: string | null, roster: Character[]): "male" | "female" | "unknown" {
  if (!speaker) return "unknown";
  const c = roster.find((r) => r.source === speaker);
  return normalizeGender(c?.gender);
}

export function SegmentFeed({
  segments,
  roster,
  filters,
  dirty,
  focusedIndex,
  onPreview,
  onAssign,
  onMarkNarration,
  onConfirm,
  onFocus,
  bulkTerm,
  showFull,
  visibleHits,
  selected,
  onToggleSelect,
  suggestions,
}: Props) {
  const markers = pendingMarkers(segments, filters, dirty);
  const hasFilter =
    filters.status || filters.speaker || filters.dirtyOnly || filters.type ||
    filters.confMin != null || filters.confMax != null || filters.search;

  // 批量 TERM 模式：bulkTerm 非空时激活；!showFull 只渲染命中段，showFull 全文可见 + 命中高亮（R2）
  // R8b：visibleHits 由 App 派生（勾選跳過已確認時已過濾 confirmed 段），SegmentFeed 不再自行計算 bulkHits
  const inBulkMode = bulkTerm !== "";
  // 命中段集合（快速查找）—— 使用 App 傳入的 visibleHits（單一真相源）
  const hitSet = new Set(visibleHits);
  // 渲染的段列表：bulk 隐藏模式只渲染命中段，showFull 全文可見（逃生口）
  const renderSegments = inBulkMode && !showFull
    ? segments.filter((s) => hitSet.has(s.index))
    : segments;

  // marker 导航（Meld 式前后）
  let markerPos = -1;
  if (focusedIndex != null) {
    markerPos = markers.indexOf(focusedIndex);
  }
  const prevMarker = markerPos > 0 ? markers[markerPos - 1] : null;
  // 无聚焦时「下一待审」跳到首个待审段；已聚焦时跳到下一个
  const nextMarker =
    focusedIndex == null
      ? (markers.length > 0 ? markers[0] : null)
      : markerPos >= 0 && markerPos < markers.length - 1
        ? markers[markerPos + 1]
        : null;

  // 段元素 ref 映射：marker 导航时 scrollIntoView + 聚焦
  const segRefs = useRef<Record<number, HTMLDivElement | null>>({});
  useEffect(() => {
    if (focusedIndex != null) {
      const el = segRefs.current[focusedIndex];
      if (el) {
        if (typeof el.scrollIntoView === "function") {
          el.scrollIntoView({ block: "start" });
        }
        const combo = el.querySelector<HTMLButtonElement>(`[data-testid="speaker-combo-${focusedIndex}"]`);
        if (combo) combo.focus();
      }
    }
  }, [focusedIndex]);

  return (
    <div className="space-y-4">
      <div className="sticky top-0 z-10 flex items-center gap-2 bg-white px-3 py-2 text-sm" data-testid="marker-bar">
        <button
          type="button"
          disabled={prevMarker == null}
          onClick={() => prevMarker != null && onFocus(prevMarker)}
          data-testid="marker-prev"
          className="rounded border border-ink/20 px-2 py-1 disabled:opacity-40"
        >
          上一待审
        </button>
        <span data-testid="marker-pos" className="text-ink/60">
          {markerPos >= 0 ? `待审 ${markerPos + 1} / ${markers.length}` : `待审 ${markers.length} 条`}
        </span>
        <button
          type="button"
          disabled={nextMarker == null}
          onClick={() => nextMarker != null && onFocus(nextMarker)}
          data-testid="marker-next"
          className="rounded border border-ink/20 px-2 py-1 disabled:opacity-40"
        >
          下一待审
        </button>
      </div>

      <div className="space-y-2">
        {renderSegments.map((seg) => {
          const dialogue = isDialogue(seg);
          const termHit = hitSet.has(seg.index);
          const hit = (hasFilter && matchesFilters(seg, filters, dirty)) || termHit;
          const dimmed = hasFilter && !hit;
          const isFocused = focusedIndex === seg.index;
          const isDirty = dirty.some((d) => d.segment_index === seg.index);
          const status = seg.meta?.status;
          const pending = isPending(seg);
          const effSpeaker = effectiveSpeaker(seg, dirty);
          const gender = genderOf(effSpeaker, roster);
          const suggestion = suggestions[seg.index];
          // 性别四态配色（R4）：hit 高亮优先；旁白段不上色
          const genderClasses = !hit && dialogue && !dimmed
            ? (gender === "male"
                ? pending
                  ? "bg-[#EFF6FF] text-[#1E40AF] border-dashed"
                  : "bg-[#DBEAFE] text-[#1E40AF] border-solid"
                : gender === "female"
                  ? pending
                    ? "bg-[#FDF2F8] text-[#9D174D] border-dashed"
                    : "bg-[#FCE7F3] text-[#9D174D] border-solid"
                  : "border-ink/15 bg-white")
            : "";

          return (
            <div
              key={seg.index}
              ref={(el) => { segRefs.current[seg.index] = el; }}
              data-testid={`segment-${seg.index}`}
              data-pending={isPending(seg) ? "true" : undefined}
              className={[
                "rounded border p-3 transition-colors",
                hit ? "border-accent bg-accent-soft" : genderClasses,
                dimmed ? "opacity-60" : "",
                isFocused ? "ring-2 ring-accent" : "",
              ].join(" ")}
              onClick={() => {
                if (dialogue) onFocus(seg.index);
              }}
            >
              {/* 主阅读：繁中译文（大号、行距放宽） */}
              <p className={`whitespace-pre-wrap text-base leading-7 ${gender === "male" ? "text-[#1E40AF]" : gender === "female" ? "text-[#9D174D]" : ""}`}>
	        原文: <div lang="ja">{seg.source}</div>
		<hr></hr>
                譯文: <div lang="zh-tw">{seg.target || seg.source}</div>
              </p>

              {dialogue && (
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  {inBulkMode && (
                    <label className="flex items-center gap-1" data-testid={`bulk-row-${seg.index}`}>
                      <input
                        type="checkbox"
                        checked={selected.has(seg.index)}
                        onChange={() => onToggleSelect(seg.index)}
                        data-testid={`bulk-check-${seg.index}`}
                      />
                      段 {seg.index}
                    </label>
                  )}
                  <SpeakerCombobox
                    segmentIndex={seg.index}
                    currentSpeaker={effSpeaker}
                    roster={roster}
                    onPreview={onPreview}
                    onConfirm={(source) => onAssign(seg.index, source)}
                    tabbable={isPending(seg)}
                  />
                  {/* LLM 預填維持原 combobox、status、confidence 呈現；規則證據另列，絕不回寫 meta。 */}
                  {suggestion && <span className="text-xs text-ink/50" data-testid={`llm-prefill-${seg.index}`}>LLM 預填</span>}
                  {status && (
                    <span
                      className={[
                        "rounded px-1.5 py-0.5 text-xs",
                        status === "confirmed" ? "bg-green-100 text-green-700" : "bg-ink/10 text-ink/70",
                      ].join(" ")}
                      data-testid={`status-${seg.index}`}
                    >
                      {STATUS_LABEL[status] ?? status}
                    </span>
                  )}
                  {typeof seg.meta?.conf === "number" && <ConfidenceBar conf={seg.meta.conf} />}
                  {isDirty && (
                    <span className="flex items-center gap-1 text-xs text-accent" data-testid={`dirty-${seg.index}`}>
                      <span className="inline-block h-2 w-2 rounded-full bg-accent" />
                      未保存
                    </span>
                  )}
                  {pending && (
                    <div className="ml-auto flex items-center gap-1">
                      <button
                        type="button"
                        disabled={effSpeaker == null || effSpeaker.trim() === ""}
                        title="套用自动检测"
                        aria-label="确认预测说话人"
                        data-testid={`confirm-${seg.index}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onConfirm(seg.index);
                        }}
                        className="rounded border border-ink/20 px-1.5 py-0.5 text-xs disabled:opacity-40"
                      >
                      ✅
                      </button>
                      <button
                        type="button"
                        title="标为旁白"
                        aria-label="标为旁白"
                        data-testid={`narration-${seg.index}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onMarkNarration(seg.index);
                        }}
                        className="rounded border border-ink/20 px-1.5 py-0.5 text-xs"
                      >
                      ❌
                      </button>
                  </div>
                )}

               {dialogue && suggestion && (
                 <RuleSuggestion
                   suggestion={suggestion}
                   roster={roster}
                   onAssign={(source) => onAssign(seg.index, source)}
                 />
               )}
                </div>
              )}

              {/* 批量 TERM 模式：命中卡附 ±6 段上下文（只读、不可选） */}
              {inBulkMode && dialogue && (
                <details className="mt-2 text-xs text-ink/60" data-testid={`bulk-context-${seg.index}`}>
                  <summary className="cursor-pointer text-ink/50">前后 ±6 段上下文</summary>
                  {(() => {
                    const pos = segments.findIndex((s) => s.index === seg.index);
                    const start = Math.max(0, pos - 6);
                    const end = Math.min(segments.length - 1, pos + 6);
                    const ctx = segments.slice(start, end + 1);
                    return (
                      <div className="mt-1 space-y-1">
                        {ctx.map((c) => (
                          <div key={c.index} className="rounded border border-ink/10 p-1.5">
                            <span className="font-mono text-ink/40">[{c.index}]</span>{" "}
                            <div lang="ja">{c.source}</div>
                            <div lang="zh-tw">{c.target || c.source}</div>
                          </div>
                        ))}
                      </div>
                    );
                  })()}
                </details>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
