// 说话人审校 Web UI 的 API 数据形状（与 trans_novel/speech_web.py 对齐）。

export interface ChapterSummary {
  index: number;
  title: string;
  status: string;
  unconfirmed_count?: number;
}

export interface BookInfo {
  title: string;
  source_lang: string;
  target_lang: string;
  chapters: ChapterSummary[];
}

export interface SegmentMeta {
  speaker?: string | null;
  conf?: number;
  status?: string;
  [key: string]: unknown;
}

export interface Segment {
  index: number;
  source: string;
  target: string | null;
  kind: string;
  meta: SegmentMeta;
}

export interface Character {
  source: string;
  target: string;
  reading?: string;
  gender?: string;
  aliases?: string[];
  note?: string;
  pragmatics?: Record<string, string>;
  [key: string]: unknown;
}

export interface ReviewCounts {
  auto: number;
  unresolved: number;
  confirmed: number;
  mixed: number;
}

export interface ChapterPayload {
  chapter: {
    index: number;
    title: string;
    segments: Segment[];
  };
  roster: Character[];
  review_counts: ReviewCounts;
  revision: string;
}

export type BatchAction = "confirm" | "assign" | "narration";

export interface BatchOperation {
  segment_index: number;
  action: BatchAction;
  speaker?: string;
}

export interface BatchRequest {
  revision: string;
  operations: BatchOperation[];
}

export interface BatchResult {
  status: "applied" | "stale";
  applied?: number;
  revision: string;
  error?: string;
}

// 前端易失 dirty 操作（未保存改动）。
export interface DirtyOp {
  segment_index: number;
  action: BatchAction;
  speaker?: string;
  // 撤销用：记录原始 meta 快照
  prev: SegmentMeta;
}
