// 说话人审校的核心状态与纯逻辑（筛选匹配、待审 marker、批量确认资格）。
import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError, fetchBook, fetchChapter, fetchSpeakerSuggestions, submitBatch } from "../api";
import type {
  BatchOperation,
  ChapterPayload,
  ChapterSummary,
  DirtyOp,
  Segment,
  SpeakerSuggestion,
} from "../types";

export interface Filters {
  status: string | null;
  speaker: string | null;
  dirtyOnly: boolean;
  type: string | null; // "dialogue" | "narration"
  confMin: number | null;
  confMax: number | null;
  search: string;
}

export const EMPTY_FILTERS: Filters = {
  status: null,
  speaker: null,
  dirtyOnly: false,
  type: null,
  confMin: null,
  confMax: null,
  search: "",
};

// 段是否为对话段（attribution state：meta 含 speaker/conf/status 任一键）。
export function isDialogue(seg: Segment): boolean {
  const m = seg.meta || {};
  return "speaker" in m || "conf" in m || "status" in m;
}

// 段是否为待审（auto 或 unresolved）。
export function isPending(seg: Segment): boolean {
  const status = seg.meta?.status;
  return status === "auto" || status === "unresolved";
}

// 高置信 + 非空预测说话人 → 可批量确认。
export function isBatchConfirmEligible(seg: Segment, confThreshold = 0.9): boolean {
  const m = seg.meta || {};
  const speaker = m.speaker;
  const conf = typeof m.conf === "number" ? m.conf : 0;
  return (
    isDialogue(seg) &&
    typeof speaker === "string" &&
    speaker.trim() !== "" &&
    conf >= confThreshold
  );
}

// 筛选匹配（高亮，不隐藏）。返回该段是否命中当前筛选。
export function matchesFilters(
  seg: Segment,
  filters: Filters,
  dirty: DirtyOp[],
): boolean {
  const m = seg.meta || {};
  if (filters.status && m.status !== filters.status) return false;
  if (filters.speaker && m.speaker !== filters.speaker) return false;
  if (filters.dirtyOnly) {
    const isDirty = dirty.some((d) => d.segment_index === seg.index);
    if (!isDirty) return false;
  }
  if (filters.type) {
    const dialogue = isDialogue(seg);
    if (filters.type === "dialogue" && !dialogue) return false;
    if (filters.type === "narration" && dialogue) return false;
  }
  if (filters.confMin != null) {
    const conf = typeof m.conf === "number" ? m.conf : 0;
    if (conf < filters.confMin) return false;
  }
  if (filters.confMax != null) {
    const conf = typeof m.conf === "number" ? m.conf : 0;
    if (conf > filters.confMax) return false;
  }
  if (filters.search) {
    const q = filters.search.toLowerCase();
    const hay = `${seg.source}\n${seg.target ?? ""}`.toLowerCase();
    if (!hay.includes(q)) return false;
  }
  return true;
}

// 待审 marker 序列：默认 auto/unresolved；激活筛选后为「匹配 且 仍可审」的交集。
export function pendingMarkers(segments: Segment[], filters: Filters, dirty: DirtyOp[]): number[] {
  const active =
    filters.status || filters.speaker || filters.dirtyOnly || filters.type ||
    filters.confMin != null || filters.confMax != null || filters.search;
  return segments
    .filter((s) => isPending(s) && (!active || matchesFilters(s, filters, dirty)))
    .map((s) => s.index);
}

// 批量确认：取高置信 + 非空说话人的段，生成本地 confirm 操作。
export function buildBatchConfirmOps(segments: Segment[]): BatchOperation[] {
  return segments
    .filter((s) => isBatchConfirmEligible(s))
    .map((s) => ({ segment_index: s.index, action: "confirm" as const }));
}

// 批量 TERM 命中：对话段 + 正则匹配（ECMAScript RegExp，非 POSIX；[[:class:]]/BRE 不支持）。
// 空 term 不构造 RegExp；非法 pattern 由调用方 try/catch 处理。
export function bulkHits(segments: Segment[], term: string): number[] {
  if (!term) return [];
  const re = new RegExp(term, "i");
  return segments
    .filter((s) => {
      if (!isDialogue(s)) return false;
      const hay = `${s.source}\n${s.target ?? ""}`;
      return re.test(hay);
    })
    .map((s) => s.index);
}

export function useSpeechReview() {
  const [bookTitle, setBookTitle] = useState("");
  const [chapters, setChapters] = useState<ChapterSummary[]>([]);
  const [chapter, setChapter] = useState<ChapterPayload | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const [dirty, setDirty] = useState<DirtyOp[]>([]);
  const [inspectorChar, setInspectorChar] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const [saving, setSaving] = useState(false);
  const [suggestions, setSuggestions] = useState<SpeakerSuggestion[]>([]);

  useEffect(() => {
    fetchBook().then((b) => {
      setBookTitle(b.title);
      setChapters(b.chapters);
      if (b.chapters.length) setSelected(b.chapters[0].index);
    }).catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    if (selected == null) return;
    let active = true;
    // 切章時先清掉舊章投影。載入規則建議不碰 dirty，也不覆寫 chapter meta。
    setSuggestions([]);
    fetchChapter(selected)
      .then((p) => {
        if (!active) return;
        setChapter(p);
        setStale(false);
      })
      .catch((e) => {
        if (active) setError(String(e));
      });
    fetchSpeakerSuggestions(selected)
      .then((payload) => {
        if (active) setSuggestions(payload.suggestions);
      })
      // 建議為輔助唯讀資料；取用失敗不可阻斷既有人工審校與保存鏈。
      .catch(() => {
        if (active) setSuggestions([]);
      });
    return () => {
      active = false;
    };
  }, [selected]);

  const setFilter = useCallback(<K extends keyof Filters>(key: K, value: Filters[K]) => {
    setFilters((f) => ({ ...f, [key]: value }));
  }, []);

  const addDirty = useCallback((op: DirtyOp) => {
    setDirty((d) => {
      const rest = d.filter((x) => x.segment_index !== op.segment_index);
      return [...rest, op];
    });
  }, []);

  const undoDirty = useCallback((index: number) => {
    setDirty((d) => d.filter((x) => x.segment_index !== index));
  }, []);

  const undoAll = useCallback(() => setDirty([]), []);

  // 切章：丢弃草稿并切换（调用方负责在 dirty 非空时先行确认）。
  const selectChapter = useCallback((idx: number) => {
    setDirty([]);
    setStale(false);
    setError(null);
    setSelected(idx);
  }, []);

  // 离页守卫：dirty 非空时关闭/刷新页面前提示（草稿易失，不写 state）。
  useEffect(() => {
    if (dirty.length === 0) return;
    const handler = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty.length]);

  // 409 恢复：重拉当前章节（新 revision），清 stale/error，保留 dirty 与 bulk 选集。
  const refreshChapter = useCallback(async () => {
    if (selected == null) return;
    try {
      const p = await fetchChapter(selected);
      setChapter(p);
      setStale(false);
      setError(null);
    } catch (e) {
      setError(String(e));
    }
  }, [selected]);

  const saveAll = useCallback(async (): Promise<boolean> => {
    if (selected == null || dirty.length === 0) return false;
    setSaving(true);
    setError(null);
    try {
      const operations: BatchOperation[] = dirty.map((d) => ({
        segment_index: d.segment_index,
        action: d.action,
        ...(d.speaker !== undefined ? { speaker: d.speaker } : {}),
      }));
      const res = await submitBatch(selected, { revision: chapter?.revision ?? "", operations });
      if (res.status === "stale") {
        setStale(true);
        setError("章节已变更（stale）：请刷新后重新审阅。");
        return false;
      } else {
        setDirty([]);
        setStale(false);
        // 重新拉取该章以同步最新 revision 与段状态
        if (selected != null) {
          const p = await fetchChapter(selected);
          setChapter(p);
          // 重拉 book 更新下拉待审数（失败静默保留旧数）
          fetchBook()
            .then((b) => {
              setBookTitle(b.title);
              setChapters(b.chapters);
            })
            .catch(() => {});
        }
        return true;
      }
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setStale(true);
        setError("章节已变更（409）：草稿已保留，请刷新。");
      } else {
        setError(String(e));
      }
      return false;
    } finally {
      setSaving(false);
    }
  }, [selected, dirty, chapter]);

  return {
    bookTitle,
    chapters,
    selected,
    setSelected,
    chapter,
    filters,
    setFilter,
    setFilters,
    dirty,
    addDirty,
    undoDirty,
    undoAll,
    selectChapter,
    refreshChapter,
    saveAll,
    inspectorChar,
    setInspectorChar,
    error,
    stale,
    saving,
    suggestions,
  };
}
