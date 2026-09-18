// 同源 JSON API 客户端（与 trans_novel/speech_web.py 的端点对齐）。
import type { BatchRequest, BatchResult, BookInfo, ChapterPayload } from "./types";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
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
    const msg =
      data && typeof data === "object" && "error" in (data as Record<string, unknown>)
        ? String((data as Record<string, unknown>).error)
        : `HTTP ${res.status}`;
    throw new ApiError(res.status, msg);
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
