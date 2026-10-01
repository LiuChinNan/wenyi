// 同源 JSON API 客户端（与 trans_novel/speech_web.py 的端点对齐）。
import type {
  BatchRequest,
  BatchResult,
  BookInfo,
  ChapterPayload,
  ConflictsPayload,
  GlossaryFixRequest,
  GlossaryFixResult,
  GlossaryListPayload,
  GlossaryRevision,
  GlossaryStateActionResult,
  NlpFixApplyResult,
  NlpFixRow,
  OccurrencesPayload,
  RefineApplyResult,
  RefineProposal,
  RefineResearchResult,
  SpeakerSuggestionsPayload,
} from "./types";

export class ApiError extends Error {
  status: number;
  code?: string;
  logTs?: string;
  constructor(status: number, message: string, code?: string, logTs?: string) {
    super(message);
    this.status = status;
    this.code = code;
    this.logTs = logTs;
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  const text = await res.text();
  let data: unknown;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) {
    const obj = (data && typeof data === "object" ? data : null) as Record<string, unknown> | null;
    const msg = obj && "error" in obj ? String(obj.error) : `HTTP ${res.status}`;
    const code = obj && "code" in obj ? String(obj.code) : undefined;
    const logTs = obj && "log_ts" in obj ? String(obj.log_ts) : undefined;
    throw new ApiError(res.status, msg, code, logTs);
  }
  return data as T;
}

export function fetchBook(): Promise<BookInfo> {
  return request<BookInfo>("/api/v1/book");
}

export function fetchChapter(ci: number): Promise<ChapterPayload> {
  return request<ChapterPayload>(`/api/v1/chapters/${ci}`);
}

export function submitBatch(ci: number, payload: BatchRequest): Promise<BatchResult> {
  return request<BatchResult>(`/api/v1/chapters/${ci}/speaker-batch`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// 規則建議是章級唯讀投影；不經 speaker-batch，也不改審校狀態。
export function fetchSpeakerSuggestions(ci: number): Promise<SpeakerSuggestionsPayload> {
  return request<SpeakerSuggestionsPayload>(`/api/v1/chapters/${ci}/speaker-suggestions`);
}

// ===== 术语审查（glossary）端点 =====

// 术语列表（book-scoped，GET 只读零副作用）。
export function fetchGlossary(status?: string, search?: string): Promise<GlossaryListPayload> {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  if (search) params.set("search", search);
  const qs = params.toString();
  return request<GlossaryListPayload>(`/api/v1/glossary${qs ? `?${qs}` : ""}`);
}

// 单术语 fix（POST，validate→upsert+keep+canonical+NER）。
export function submitGlossaryFix(payload: GlossaryFixRequest): Promise<GlossaryFixResult> {
  return request<GlossaryFixResult>("/api/v1/glossary/fix", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// 采纳当前术语：人工裁定最终译法，标为 ok 并清除未决冲突。
export function submitGlossaryResolve(
  term: string,
  target: string,
  revision: string,
): Promise<GlossaryFixResult> {
  return request<GlossaryFixResult>("/api/v1/glossary/resolve", {
    method: "POST",
    body: JSON.stringify({ term, target, revision }),
  });
}

// 詞條確認只切 keep；後端以 revision、退役狀態與未決衝突數守衛。
export function submitGlossaryConfirm(term: string, revision: string): Promise<GlossaryStateActionResult> {
  return request<GlossaryStateActionResult>("/api/v1/glossary/confirm", {
    method: "POST",
    body: JSON.stringify({ term, revision }),
  });
}

// 取消確認只清 keep；不回寫詞條欄位或衝突狀態。
export function submitGlossaryUnconfirm(term: string, revision: string): Promise<GlossaryStateActionResult> {
  return request<GlossaryStateActionResult>("/api/v1/glossary/unconfirm", {
    method: "POST",
    body: JSON.stringify({ term, revision }),
  });
}

// 单术语退役：软删除，保留术语历史供后续复核。
export function submitGlossaryRetire(term: string, revision: string): Promise<GlossaryFixResult> {
  return request<GlossaryFixResult>("/api/v1/glossary/retire", {
    method: "POST",
    body: JSON.stringify({ term, revision }),
  });
}

// 术语 grep 命中位点（GET，只读零副作用）。
export function fetchOccurrences(term: string, skipReviewed = true): Promise<OccurrencesPayload> {
  const encoded = encodeURIComponent(term);
  const qs = skipReviewed ? "?skip_reviewed=true" : "";
  return request<OccurrencesPayload>(`/api/v1/glossary/${encoded}/occurrences${qs}`);
}

// nlp-fix-apply（POST，import_pack 同书回放，回 5 计数）。
export function submitNlpFixApply(rows: NlpFixRow[], revision: GlossaryRevision): Promise<NlpFixApplyResult> {
  return request<NlpFixApplyResult>("/api/v1/glossary/nlp-fix-apply", {
    method: "POST",
    body: JSON.stringify({ rows, revision }),
  });
}

// 术语研议 research（POST，LLM 深度研究，零写库，回 proposal 或 no_suggestion）。
export function refineResearch(term: string): Promise<RefineResearchResult> {
  return request<RefineResearchResult>("/api/v1/glossary/refine/research", {
    method: "POST",
    body: JSON.stringify({ term }),
  });
}

// 术语研议 apply（POST，confirm=true 后 upsert 落库 + set_keep）。
// noteOnly=true 时仅写备注/别名（target 对齐既有条目，走 unchanged 合并分支）。
export function refineApply(
  proposal: RefineProposal,
  confirm: boolean,
  revision: GlossaryRevision,
  noteOnly?: boolean,
): Promise<RefineApplyResult> {
  return request<RefineApplyResult>("/api/v1/glossary/refine/apply", {
    method: "POST",
    body: JSON.stringify({ proposal, confirm, revision, note_only: noteOnly ?? false }),
  });
}

// 术语冲突只读投影（GET，term_conflicts 行，零写）。
export function fetchConflicts(term: string): Promise<ConflictsPayload> {
  return request<ConflictsPayload>(`/api/v1/glossary/${encodeURIComponent(term)}/conflicts`);
}
