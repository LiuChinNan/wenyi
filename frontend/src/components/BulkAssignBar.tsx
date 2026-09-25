// 对话审查面板的 TERM 批量指派操作条：过滤 + 选集 + 角色下拉 + 应用。
// 复用 GrepScroller 的 select-apply 闭环形态；角色下拉沿用 SpeakerCombobox 的 target/(source) 消歧规则。
import type { Character } from "../types";
import { SpeakerCombobox } from "./SpeakerCombobox";

interface Props {
  bulkTerm: string;
  setBulkTerm: (v: string) => void;
  hits: number[];
  selected: Set<number>;
  onToggleSelect: (index: number) => void;
  onSelectAll: () => void;
  onClear: () => void;
  targetSpeaker: string | null;
  setTargetSpeaker: (v: string | null) => void;
  onApply: () => void;
  showFull: boolean;
  setShowFull: (v: boolean) => void;
  roster: Character[];
  // 选中段中已确认（status=confirmed）的计数，用于应用按钮文案预告
  confirmedCount: number;
  // R7：非法正则 pattern 报错（ECMAScript RegExp）
  regexError: string | null;
  // R8：跳过已确认（默认不勾）
  skipConfirmed: boolean;
  onSkipConfirmedChange: (v: boolean) => void;
  // R9：跳过已指派（默认不勾）
  skipAssigned: boolean;
  onSkipAssignedChange: (v: boolean) => void;
  // R9：隐藏的已指派命中数（非 confirmed 部分）
  assignedCount: number;
}

export function BulkAssignBar({
  bulkTerm,
  setBulkTerm,
  hits,
  selected,
  onToggleSelect,
  onSelectAll,
  onClear,
  targetSpeaker,
  setTargetSpeaker,
  onApply,
  showFull,
  setShowFull,
  roster,
  confirmedCount,
  regexError,
  skipConfirmed,
  onSkipConfirmedChange,
  skipAssigned,
  onSkipAssignedChange,
  assignedCount,
}: Props) {
  // R1：空 TERM 时 bulk 区只显示输入提示，不列段、不显示操作控件。
  if (!bulkTerm) {
    return (
      <div className="rounded border border-ink/15 bg-white p-2 text-sm" data-testid="bulk-assign-bar">
        <label className="flex items-center gap-2">
          <input
            type="search"
            data-testid="bulk-term"
            placeholder="正则过滤原文/译文，如：哈+|（笑）…"
            value={bulkTerm}
            onChange={(e) => setBulkTerm(e.target.value)}
            className="w-48 rounded border border-ink/20 px-2 py-1"
          />
          <span className="text-ink/50">输入正则聚焦待批量指派的对话段。</span>
        </label>
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-2 rounded border border-ink/15 bg-white p-2 text-sm" data-testid="bulk-assign-bar">
      {/* TERM 输入（正则） */}
      <label className="flex items-center gap-1">
        <input
          type="search"
          data-testid="bulk-term"
          placeholder="正则过滤原文/译文，如：哈+|（笑）…"
          value={bulkTerm}
          onChange={(e) => setBulkTerm(e.target.value)}
          className="w-48 rounded border border-ink/20 px-2 py-1"
        />
      </label>

      {/* R7：非法正则 pattern 行内报错 */}
      {regexError && (
        <span className="text-red-600 text-xs" data-testid="bulk-regex-error">
          正则错误：{regexError}
        </span>
      )}

      {/* 计数；正则错误时显示 0 命中 */}
      <span className="text-ink/60" data-testid="bulk-count">
        {regexError
          ? "无匹配对话段。"
          : hits.length === 0
            ? "无匹配对话段。"
            : `共 ${hits.length} 处命中，已选 ${selected.size}`}
      </span>

      {/* 全选 / 清空（无命中或正则错误时禁用全选） */}
      <button
        type="button"
        onClick={onSelectAll}
        disabled={hits.length === 0 || !!regexError}
        className="rounded border border-ink/20 px-2 py-1 disabled:opacity-40"
        data-testid="bulk-select-all"
      >
        全选
      </button>
      <button
        type="button"
        onClick={onClear}
        className="rounded border border-ink/20 px-2 py-1"
        data-testid="bulk-clear"
      >
        清空
      </button>

      {/* 角色下拉：与行内 combobox 共用编号、消歧与键盘确认行为。 */}
      <SpeakerCombobox
        segmentIndex="bulk"
        currentSpeaker={targetSpeaker}
        roster={roster}
        onPreview={() => {}}
        onConfirm={setTargetSpeaker}
        testId="bulk-speaker"
        ariaLabel="批量目标角色"
        emptyLabel="选择角色…"
      />

      {/* R8：跳过已确认 checkbox（默认不勾；TERM 切换保留，切章清空） */}
      <label className="flex items-center gap-1">
        <input
          type="checkbox"
          checked={skipConfirmed}
          onChange={(e) => onSkipConfirmedChange(e.target.checked)}
          data-testid="bulk-skip-confirmed"
        />
        跳过已确认
      </label>

      {/* R9：跳过已指派 checkbox（默认不勾；TERM 切换保留，切章清空） */}
      <label className="flex items-center gap-1">
        <input
          type="checkbox"
          checked={skipAssigned}
          onChange={(e) => onSkipAssignedChange(e.target.checked)}
          data-testid="bulk-skip-assigned"
        />
        跳过已指派
      </label>

      {/* 应用按钮（正则错误/0选/无角色时禁用；任一 skip 勾选时 M'=0 也禁用） */}
      {(() => {
        const effectiveCount = selected.size;
        const disabled =
          effectiveCount === 0 || targetSpeaker === null || !!regexError;
        // 统一文案：两开关全关 → R4；任一 skip 开 → 跳过{parts}
        const anySkip = skipConfirmed || skipAssigned;
        let label: string;
        if (!anySkip) {
          label = `应用选集（${selected.size}，其中已确认 ${confirmedCount}）`;
        } else {
          const parts: string[] = [];
          if (confirmedCount > 0) parts.push(`${confirmedCount}确认`);
          if (assignedCount > 0) parts.push(`${assignedCount}指派`);
          const skipText = parts.length > 0 ? `，跳过 ${parts.join("、")}` : "";
          label = `应用选集（${selected.size}${skipText}）`;
        }
        return (
          <button
            type="button"
            onClick={onApply}
            disabled={disabled}
            className="rounded bg-accent px-3 py-1 text-white disabled:opacity-50"
            data-testid="bulk-apply"
          >
            {label}
          </button>
        );
      })()}

      {/* 全文对照切换 */}
      <label className="flex items-center gap-1">
        <input
          type="checkbox"
          checked={showFull}
          onChange={(e) => setShowFull(e.target.checked)}
          data-testid="bulk-show-full"
        />
        显示全文对照
      </label>
    </div>
  );
}
