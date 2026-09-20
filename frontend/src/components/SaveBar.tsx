// 保存栏：未保存改动计数、可展开变更摘要、撤销、全部保存。
import { useState } from "react";
import type { DirtyOp } from "../types";

interface Props {
  dirty: DirtyOp[];
  saving: boolean;
  stale: boolean;
  onUndoAll: () => void;
  onUndoOne: (index: number) => void;
  onSaveAll: () => void;
  roster: { source: string; target: string }[];
  // 409 恢复：stale 时显示「刷新章节（保留草稿）」按钮
  onRefresh?: () => void;
}

const ACTION_LABEL: Record<string, string> = {
  confirm: "确认",
  assign: "指派",
  narration: "旁白",
};

export function SaveBar({ dirty, saving, stale, onUndoAll, onUndoOne, onSaveAll, roster, onRefresh }: Props) {
  const [showSummary, setShowSummary] = useState(false);
  const nameOf = (source: string | undefined) => {
    if (!source) return "（旁白）";
    const c = roster.find((r) => r.source === source);
    return c ? c.target || c.source : source;
  };

  return (
    <div className="sticky bottom-0 border-t border-ink/15 bg-white p-3" data-testid="save-bar">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span data-testid="dirty-count">
          {dirty.length > 0 ? `未保存改动：${dirty.length} 条` : "无未保存改动"}
        </span>
        {stale && (
          <span className="rounded bg-red-100 px-2 py-0.5 text-xs text-red-700" data-testid="stale-flag">
            章节已变更（stale）：请刷新后重新审阅
          </span>
        )}
        {stale && onRefresh && (
          <button
            type="button"
            onClick={onRefresh}
            disabled={saving}
            className="rounded border border-accent px-2 py-1 text-xs text-accent disabled:opacity-50"
            data-testid="refresh-chapter"
          >
            刷新章节（保留草稿）
          </button>
        )}
        <div className="ml-auto flex items-center gap-2">
          {dirty.length > 0 && (
            <>
              <button
                type="button"
                onClick={() => setShowSummary((s) => !s)}
                className="rounded border border-ink/20 px-2 py-1"
                data-testid="summary-toggle"
              >
                {showSummary ? "收起变更摘要" : "展开变更摘要"}
              </button>
              <button
                type="button"
                onClick={onUndoAll}
                className="rounded border border-ink/20 px-2 py-1"
                data-testid="undo-all"
              >
                撤销全部
              </button>
              <button
                type="button"
                onClick={onSaveAll}
                disabled={saving}
                className="rounded bg-accent px-3 py-1 text-white disabled:opacity-50"
                data-testid="save-all"
              >
                {saving ? "保存中…" : "全部保存"}
              </button>
            </>
          )}
        </div>
      </div>
      {showSummary && dirty.length > 0 && (
        <ul className="mt-2 space-y-1 text-xs text-ink/70" data-testid="change-summary">
          {dirty.map((d) => (
            <li key={d.segment_index} className="flex items-center gap-2">
              <span>段 {d.segment_index}</span>
              <span className="text-ink/50">
                {ACTION_LABEL[d.action] ?? d.action}
                {d.speaker ? ` → ${nameOf(d.speaker)}` : ""}
              </span>
              <button
                type="button"
                onClick={() => onUndoOne(d.segment_index)}
                className="ml-auto text-accent underline"
                data-testid={`undo-one-${d.segment_index}`}
              >
                撤销此条
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
