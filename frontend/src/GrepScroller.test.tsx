// 术语 grep 选集 scroller（铺）行为测试：空选禁用、多选发 idx 列表、计数渲染。
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "./App";

vi.mock("./api", () => {
  const book = {
    title: "测试之书",
    source_lang: "ja",
    target_lang: "zh-Hant",
    chapters: [],
  };
  const glossaryList = {
    pair: "ja->zh-Hant",
    count: 2,
    glossary_revision: "rev-g0",
    terms: [
      {
        source: "です",
        target: "推荐译法",
        reading: "ヨノ",
        type: "TERM",
        type_secondary: "",
        gender: "unknown",
        aliases: ["です"],
        first_chapter: 1,
        note: "冷静主角",
        status: "ok",
        provenance: "human",
        keep: false,
        verdict: "keep",
        reason: "",
      },
      {
        source: "ます",
        target: "",
        reading: "マス",
        type: "TERM",
        type_secondary: "",
        gender: "unknown",
        aliases: [],
        first_chapter: 1,
        note: "",
        status: "ok",
        provenance: "human",
        keep: false,
        verdict: "keep",
        reason: "",
      },
    ],
  };
  const occurrences = {
    term: "です",
    count: 3,
    occurrences: [
      { index: "1:0:0", chapter: 1, segment: 0, occurrence: 0, surface: "です", snippet: "彼は静かに笑った。", target: null },
      { index: "1:1:0", chapter: 1, segment: 1, occurrence: 0, surface: "です", snippet: "彼女は頷いた。", target: null },
      { index: "2:0:1", chapter: 2, segment: 0, occurrence: 1, surface: "です", snippet: "二人は別れた。", target: null },
    ],
  };
  const fixResult = {
    status: "applied",
    upserted: 2,
    ner_applied: 1,
    no_db_claims: 0,
    collisions: 0,
    skipped: 0,
    revision: "rev-g1",
  };
  return {
    fetchBook: vi.fn().mockResolvedValue(book),
    fetchChapter: vi.fn().mockResolvedValue({
      chapter: { index: 0, title: "第一章", segments: [] },
      roster: [],
      review_counts: { auto: 0, unresolved: 0, confirmed: 0, mixed: 0 },
      revision: "rev-0",
    }),
    submitBatch: vi.fn().mockResolvedValue({ status: "applied", applied: 0, revision: "rev-1" }),
    fetchGlossary: vi.fn().mockResolvedValue(glossaryList),
    submitGlossaryFix: vi.fn().mockResolvedValue({
      status: "applied",
      term: "です",
      upsert_result: "unchanged",
      keep_set: true,
      canonical_updated: 0,
      occurrences_written: 0,
      revision: "rev-g1",
    }),
    submitGlossaryAdopt: vi.fn().mockResolvedValue({
      status: "applied",
      term: "です",
      upsert_result: "unchanged",
      keep_set: true,
      canonical_updated: 0,
      occurrences_written: 0,
      revision: "rev-g1",
    }),
    fetchOccurrences: vi.fn().mockResolvedValue(occurrences),
    submitNlpFixApply: vi.fn().mockResolvedValue(fixResult),
    refineResearch: vi.fn().mockResolvedValue({ status: "no_suggestion", term: "です" }),
    refineApply: vi.fn().mockResolvedValue({
      status: "applied",
      term: "です",
      upsert_result: "unchanged",
      keep_set: true,
      note_truncated: false,
      revision: "rev-g1",
    }),
    fetchConflicts: vi.fn().mockResolvedValue({ term: "です", count: 0, conflicts: [] }),
    ApiError: class ApiError extends Error {
      status: number;
      constructor(status: number, message: string) {
        super(message);
        this.status = status;
        this.name = "ApiError";
      }
    },
  };
});

import * as api from "./api";

async function renderGlossary() {
  window.location.hash = "#/glossary";
  render(<App />);
  await waitFor(() => {
    expect(screen.getByTestId("glossary-grid")).toBeTruthy();
  });
}

describe("术语 grep 选集 scroller（铺）", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    (api.fetchOccurrences as unknown as ReturnType<typeof vi.fn>).mockReset().mockResolvedValue({
      term: "です",
      count: 3,
      occurrences: [
        { index: "1:0:0", chapter: 1, segment: 0, occurrence: 0, surface: "です", snippet: "彼は静かに笑った。", target: null },
        { index: "1:1:0", chapter: 1, segment: 1, occurrence: 0, surface: "です", snippet: "彼女は頷いた。", target: null },
        { index: "2:0:1", chapter: 2, segment: 0, occurrence: 1, surface: "です", snippet: "二人は別れた。", target: null },
      ],
    });
    window.location.hash = "";
  });

  it("空选时应用按钮禁用", async () => {
    await renderGlossary();
    // 选一个术语 → 拉取命中位点
    await screen.getByTestId("glossary-row-です").click();
    await waitFor(() => {
      expect(screen.getByTestId("grep-scroller")).toBeTruthy();
      expect(screen.getByTestId("grep-row-1:0:0")).toBeTruthy();
    });
    // 未勾选任何位点 → 应用按钮禁用
    expect((screen.getByTestId("grep-apply") as HTMLButtonElement).disabled).toBe(true);
  });

  it("多选位点发送 idx 列表 + 计数渲染", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    await user.click(screen.getByTestId("glossary-row-です"));
    await waitFor(() => {
      expect(screen.getByTestId("grep-row-1:0:0")).toBeTruthy();
    });
    // 勾选两个位点
    await user.click(screen.getByTestId("grep-check-1:0:0"));
    await user.click(screen.getByTestId("grep-check-2:0:1"));
    // 应用按钮启用
    expect((screen.getByTestId("grep-apply") as HTMLButtonElement).disabled).toBe(false);
    await user.click(screen.getByTestId("grep-apply"));
    // 断言 submitNlpFixApply 收到 2 行（term + idx）
    await waitFor(() => {
      const calls = (api.submitNlpFixApply as unknown as ReturnType<typeof vi.fn>).mock.calls as Array<unknown[]>;
      const args = calls[calls.length - 1];
      const rows = args?.[0] as Array<{ term: string; idx: string }>;
      expect(rows).toHaveLength(2);
      expect(rows[0].term).toBe("です");
      expect(rows[0].idx).toBe("1:0:0");
      expect(rows[1].idx).toBe("2:0:1");
      // 计数渲染
      expect(screen.getByTestId("grep-result").textContent).toContain("upserted 2");
      expect(screen.getByTestId("grep-result").textContent).toContain("NER 1");
      expect(screen.getByTestId("grep-result").textContent).toContain("跳过 0");
    });
  });

  it("表头全选、半选、取消全选与按钮计数一致", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    await user.click(screen.getByTestId("glossary-row-です"));
    await waitFor(() => expect(screen.getByTestId("grep-row-1:0:0")).toBeTruthy());

    const header = screen.getByTestId("grep-select-all-checkbox") as HTMLInputElement;
    expect(header.checked).toBe(false);
    expect(header.indeterminate).toBe(false);
    await user.click(screen.getByTestId("grep-select-all"));
    expect(header.checked).toBe(true);
    expect(header.indeterminate).toBe(false);
    expect((screen.getByTestId("grep-apply") as HTMLButtonElement).textContent).toContain("3");

    await user.click(screen.getByTestId("grep-check-1:0:0"));
    expect(header.checked).toBe(false);
    expect(header.indeterminate).toBe(true);
    expect((screen.getByTestId("grep-apply") as HTMLButtonElement).textContent).toContain("2");

    await user.click(screen.getByTestId("grep-deselect-all"));
    expect(header.checked).toBe(false);
    expect(header.indeterminate).toBe(false);
    expect((screen.getByTestId("grep-apply") as HTMLButtonElement).disabled).toBe(true);
  });

  it("行动区 tabs 以 occurrence 计数标注并保留选择状态", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    await user.click(screen.getByTestId("glossary-row-です"));
    await waitFor(() => expect(screen.getByTestId("term-action-tab-nlp").textContent).toContain("3"));
    await user.click(screen.getByTestId("term-action-tab-refine"));
    expect(screen.getByTestId("term-action-tab-refine").getAttribute("aria-selected")).toBe("true");
    expect(screen.getByTestId("term-action-tab-nlp").getAttribute("aria-selected")).toBe("false");
  });

  it("迟到的前一 source occurrence 响应不会覆盖当前表", async () => {
    const user = userEvent.setup();
    let resolveOld: ((value: import("./types").OccurrencesPayload) => void) | undefined;
    (api.fetchOccurrences as unknown as ReturnType<typeof vi.fn>)
      .mockImplementation((term: string, _skipReviewed: boolean, signal?: AbortSignal) => {
        // 工作台计数预取传 signal；本例只控制行动区两次无 signal 的读请求。
        if (signal) return Promise.resolve({ term, count: 0, occurrences: [] });
        if (term === "です") return new Promise((resolve) => { resolveOld = resolve; });
        return Promise.resolve({ term: "ます", count: 1, occurrences: [{ index: "9:0:0", chapter: 9, segment: 0, occurrence: 0, surface: "ます", snippet: "当前词", target: null }] });
      });
    await renderGlossary();
    await user.click(screen.getByTestId("glossary-row-です"));
    await user.click(screen.getByTestId("glossary-row-ます"));
    await waitFor(() => expect(screen.getByTestId("grep-row-9:0:0")).toBeTruthy());
    resolveOld?.({ term: "です", count: 1, occurrences: [{ index: "1:0:0", chapter: 1, segment: 0, occurrence: 0, surface: "です", snippet: "旧词", target: null }] });
    await Promise.resolve();
    expect(screen.queryByTestId("grep-row-1:0:0")).toBeNull();
  });

  it("切换 source 清空选集，且 nlp-fix 行保留 no_db", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    await user.click(screen.getByTestId("glossary-row-です"));
    await waitFor(() => expect(screen.getByTestId("grep-row-1:0:0")).toBeTruthy());
    await user.click(screen.getByTestId("grep-no-db"));
    await user.click(screen.getByTestId("grep-select-all"));
    await user.click(screen.getByTestId("grep-apply"));
    await waitFor(() => {
      const calls = (api.submitNlpFixApply as unknown as ReturnType<typeof vi.fn>).mock.calls as Array<unknown[]>;
      const rows = calls[calls.length - 1]?.[0] as Array<{ no_db?: string }>;
      expect(rows).toHaveLength(3);
      expect(rows[0].no_db).toBe("1");
    });

    await user.click(screen.getByTestId("grep-select-all"));
    expect((screen.getByTestId("grep-apply") as HTMLButtonElement).disabled).toBe(false);
    await user.click(screen.getByTestId("glossary-row-ます"));
    await waitFor(() => {
      expect((screen.getByTestId("grep-apply") as HTMLButtonElement).disabled).toBe(true);
      expect((screen.getByTestId("grep-select-all-checkbox") as HTMLInputElement).checked).toBe(false);
    });
  });
});
