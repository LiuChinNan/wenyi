// 术语审查 grid（定）行为测试：编辑产 dirty、type 白名单外拦截、save 调 fix、409 留草稿。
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
        gender: "",
        aliases: ["です"],
        first_chapter: 1,
        note: "冷静主角",
        status: "conflict",
        provenance: "human",
        keep: true,
        verdict: "keep",
        reason: "",
      },
      {
        source: "山田",
        target: "山田",
        reading: "ヤマダ",
        type: "称谓", // legacy 类型（白名单外）
        type_secondary: "",
        gender: "男",
        aliases: [],
        first_chapter: 2,
        note: "",
        status: "ok",
        provenance: "auto",
        keep: false,
        verdict: "noise",
        reason: "type_not_whitelisted:称谓",
      },
    ],
  };
  const fixResult = {
    status: "applied",
    term: "です",
    upsert_result: "unchanged",
    keep_set: true,
    canonical_updated: 0,
    occurrences_written: 0,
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
    submitGlossaryFix: vi.fn().mockResolvedValue(fixResult),
    submitGlossaryResolve: vi.fn().mockResolvedValue(fixResult),
    fetchOccurrences: vi.fn().mockResolvedValue({ term: "です", count: 0, occurrences: [] }),
    submitNlpFixApply: vi.fn().mockResolvedValue({
      status: "applied",
      upserted: 0,
      ner_applied: 0,
      no_db_claims: 0,
      collisions: 0,
      skipped: 0,
      revision: "rev-g1",
    }),
    refineResearch: vi.fn().mockResolvedValue({ status: "no_suggestion", term: "です" }),
    refineApply: vi.fn().mockResolvedValue({
      status: "applied",
      term: "です",
      upsert_result: "unchanged",
      keep_set: true,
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
    expect(screen.getByTestId("glossary-target-です")).toBeTruthy();
  });
}

describe("术语审查 grid（定）", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.location.hash = "";
  });

  it("编辑术语字段产生 dirty", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    // 编辑「です」的译法 → 产生一条 dirty
    const targetInput = screen.getByTestId("glossary-target-です");
    await user.clear(targetInput);
    await user.type(targetInput, "新译法");
    await user.tab();
    await waitFor(() => expect(screen.getByTestId("glossary-dirty-count").textContent).toContain("1"));
  });

  it("白名单外 type 客户端拦截保存，选有效类型后放行", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    // 编辑「山田」（type=称谓，白名单外）→ 产生 dirty，保存被拦截
    await user.type(screen.getByTestId("glossary-target-山田"), "山田新译法");
    await user.tab();
    await waitFor(() => expect(screen.getByTestId("glossary-dirty-count").textContent).toContain("1"));
    // 白名单外类型 → 拦截提示 + 保存禁用
    expect(screen.getByTestId("glossary-blocked-flag")).toBeTruthy();
    const saveBtn = screen.getByTestId("glossary-save-all") as HTMLButtonElement;
    expect(saveBtn.disabled).toBe(true);
    // 选择有效类型（PERSON）→ 拦截解除，保存可用
    await user.selectOptions(screen.getByTestId("glossary-type-山田"), "PERSON");
    await user.tab();
    expect(screen.queryByTestId("glossary-blocked-flag")).toBeNull();
    expect((screen.getByTestId("glossary-save-all") as HTMLButtonElement).disabled).toBe(false);
  });

  it("保存调用 glossary/fix 端点", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    const targetInput = screen.getByTestId("glossary-target-です");
    await user.clear(targetInput);
    await user.type(targetInput, "新译法");
    await user.tab();
    await waitFor(() => expect(screen.getByTestId("glossary-dirty-count").textContent).toContain("1"));
    await user.click(screen.getByTestId("glossary-save-all"));
    await waitFor(() => {
      const calls = (api.submitGlossaryFix as unknown as ReturnType<typeof vi.fn>).mock.calls as Array<unknown[]>;
      const payload = calls[calls.length - 1]?.[0] as Record<string, unknown>;
      expect(payload.term).toBe("です");
      expect(payload.target).toBe("新译法");
      expect(payload.revision).toBe("rev-g0");
    });
  });

  it("未改值离开 text/select 不产生草稿", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    await user.click(screen.getByTestId("glossary-target-です"));
    await user.tab();
    await user.click(screen.getByTestId("glossary-gender-です"));
    await user.tab();
    expect(screen.getByTestId("glossary-dirty-count").textContent).toContain("无未保存改动");
  });

  it("alias_to 與 canonical 互斥且隨保存送出", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    // 填 alias_to → canonical 保持未勾
    await user.type(screen.getByTestId("glossary-alias-to-です"), "羽根田ゼミ");
    const canonicalBox = screen.getByTestId("glossary-canonical-です") as HTMLInputElement;
    expect(canonicalBox.checked).toBe(false);
    // 勾選提升 → alias_to 被清空（互斥）
    await user.click(canonicalBox);
    expect(canonicalBox.checked).toBe(true);
    expect((screen.getByTestId("glossary-alias-to-です") as HTMLInputElement).value).toBe("");
    await user.click(screen.getByTestId("glossary-save-all"));
    await waitFor(() => {
      const calls = (api.submitGlossaryFix as unknown as ReturnType<typeof vi.fn>).mock.calls as Array<unknown[]>;
      const payload = calls[calls.length - 1]?.[0] as Record<string, unknown>;
      expect(payload.term).toBe("です");
      expect(payload.canonical).toBe(true);
    });
  });

  it("409 时保留草稿并显示 stale 标记", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    // 模拟 409：submitGlossaryFix 抛出 ApiError(409)
    (api.submitGlossaryFix as unknown as ReturnType<typeof vi.fn>).mockRejectedValue(
      new (api.ApiError as unknown as new (s: number, m: string) => api.ApiError)(409, "stale"),
    );
    await user.clear(screen.getByTestId("glossary-target-です"));
    await user.type(screen.getByTestId("glossary-target-です"), "新译法");
    await user.tab();
    await waitFor(() => expect(screen.getByTestId("glossary-dirty-count").textContent).toContain("1"));
    await user.click(screen.getByTestId("glossary-save-all"));
    // stale 标记显示，草稿保留（dirty 计数仍为 1）
    await waitFor(() => expect(screen.getByTestId("glossary-stale-flag")).toBeTruthy());
    expect(screen.getByTestId("glossary-dirty-count").textContent).toContain("1");
  });

  it("采纳当前词后刷新为 ok、keep，并清除同词草稿", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    await user.clear(screen.getByTestId("glossary-target-です"));
    await user.type(screen.getByTestId("glossary-target-です"), "采纳译法");
    await user.tab();
    await waitFor(() => expect(screen.getByTestId("glossary-dirty-count").textContent).toContain("1"));
    (api.fetchGlossary as unknown as ReturnType<typeof vi.fn>).mockResolvedValue({
      pair: "ja->zh-Hant",
      count: 2,
      glossary_revision: "rev-g1",
      terms: [
        {
          source: "です",
          target: "采纳译法",
          reading: "ヨノ",
          type: "TERM",
          type_secondary: "",
          gender: "",
          aliases: ["です"],
          first_chapter: 1,
          note: "冷静主角",
          status: "ok",
          provenance: "human",
          keep: true,
          verdict: "keep",
          reason: "",
        },
        {
          source: "山田",
          target: "山田",
          reading: "ヤマダ",
          type: "称谓",
          type_secondary: "",
          gender: "男",
          aliases: [],
          first_chapter: 2,
          note: "",
          status: "ok",
          provenance: "auto",
          keep: false,
          verdict: "noise",
          reason: "type_not_whitelisted:称谓",
        },
      ],
    });
    await user.click(screen.getByTestId("glossary-adopt"));
    await waitFor(() => {
      const calls = (api.submitGlossaryResolve as unknown as ReturnType<typeof vi.fn>).mock.calls as Array<unknown[]>;
      const [term, target, revision] = calls[calls.length - 1] as [string, string, string];
      expect(term).toBe("です");
      expect(target).toBe("采纳译法");
      expect(revision).toBe("rev-g0");
      expect(screen.getByTestId("glossary-status-です").textContent).toBe("ok");
      expect(screen.getByTestId("glossary-keep-です").textContent).toBe("是");
      expect(screen.getByTestId("glossary-dirty-count").textContent).toBe("无未保存改动");
    });
  });

  it("F3：同词多字段编辑合并为一条 dirty（不覆盖）", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    // 编辑「です」的译法 + 性别（两个字段）→ 应合并为一条 dirty（F3）
    const targetInput = screen.getByTestId("glossary-target-です");
    await user.clear(targetInput);
    await user.type(targetInput, "新译法");
    await user.selectOptions(screen.getByTestId("glossary-gender-です"), "male");
    // 两个字段编辑合并 → dirty 计数仍为 1（非 2）
    await waitFor(() => expect(screen.getByTestId("glossary-dirty-count").textContent).toContain("1"));
  });

  it("F4：提交时 gender 映射为后端值域（female→女）", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    // 「山田」后端性别男（读入 normalize 为 male），改选 female（产生 dirty，gender=female）
    expect((screen.getByTestId("glossary-gender-山田") as HTMLSelectElement).value).toBe("male");
    await user.selectOptions(screen.getByTestId("glossary-gender-山田"), "female");
    // 白名单外 type（称谓）需先选有效类型才能保存
    await user.selectOptions(screen.getByTestId("glossary-type-山田"), "PERSON");
    await waitFor(() => expect(screen.getByTestId("glossary-dirty-count").textContent).toContain("1"));
    await user.click(screen.getByTestId("glossary-save-all"));
    await waitFor(() => {
      const calls = (api.submitGlossaryFix as unknown as ReturnType<typeof vi.fn>).mock.calls as Array<unknown[]>;
      const payload = calls[calls.length - 1]?.[0] as Record<string, unknown>;
      // F4：gender 从前端 enum "female" 映射为后端值域 "女"
      expect(payload.gender).toBe("女");
    });
  });

  it("读入边界：后端性别值域映射到前端 enum（男→male，空→unknown）", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    // 首词「です」后端性别空 → unknown
    expect((screen.getByTestId("glossary-gender-です") as HTMLSelectElement).value).toBe("unknown");
    // 「山田」后端性别男 → male（此前缺 normalize，全掉进 unknown）
    await waitFor(() => {
      expect((screen.getByTestId("glossary-gender-山田") as HTMLSelectElement).value).toBe("male");
    });
  });

  it("默认按 grep_count 降序排列", async () => {
    (api.fetchOccurrences as unknown as ReturnType<typeof vi.fn>).mockImplementation((term: string) => Promise.resolve({
      term,
      count: term === "山田" ? 8 : 3,
      occurrences: [],
    }));
    await renderGlossary();

    await waitFor(() => {
      const rows = screen.getAllByTestId(/^glossary-row-/);
      expect(rows.map((row) => row.getAttribute("data-testid"))).toEqual([
        "glossary-row-山田",
        "glossary-row-です",
      ]);
    });
    expect(screen.getByTestId("glossary-sort-grep_count").textContent).toContain("命中数 ↓");
  });

  it("待定 grep_count 以 -1 下沉，计数返回后重排", async () => {
    let resolveYamada: ((value: { term: string; count: number; occurrences: never[] }) => void) | undefined;
    (api.fetchOccurrences as unknown as ReturnType<typeof vi.fn>).mockImplementation((term: string) => {
      if (term === "です") return Promise.resolve({ term, count: 2, occurrences: [] });
      return new Promise((resolve) => {
        resolveYamada = resolve;
      });
    });
    await renderGlossary();

    await waitFor(() => expect(screen.getByTestId("glossary-grep-count-です").textContent).toBe("2"));
    expect(screen.getByTestId("glossary-grep-count-山田").textContent).toBe("—");
    expect(screen.getAllByTestId(/^glossary-row-/)[0].getAttribute("data-testid")).toBe("glossary-row-です");

    resolveYamada?.({ term: "山田", count: 5, occurrences: [] });
    await waitFor(() => expect(screen.getAllByTestId(/^glossary-row-/)[0].getAttribute("data-testid")).toBe("glossary-row-山田"));
  });

  it("grep_count 已缓存 source 在筛选往返后不重拉", async () => {
    const fetchOccurrences = api.fetchOccurrences as unknown as ReturnType<typeof vi.fn>;
    fetchOccurrences.mockImplementation((term: string) => Promise.resolve({ term, count: 1, occurrences: [] }));
    const user = userEvent.setup();
    await renderGlossary();
    await waitFor(() => expect(fetchOccurrences).toHaveBeenCalledTimes(2));

    await user.selectOptions(screen.getByTestId("glossary-filter-verdict"), "keep");
    await user.selectOptions(screen.getByTestId("glossary-filter-verdict"), "");
    await waitFor(() => expect(screen.getAllByTestId(/^glossary-row-/)).toHaveLength(2));
    expect(fetchOccurrences).toHaveBeenCalledTimes(2);
  });

  it("grep_count 返回后保留 source 选中与 dirty 草稿", async () => {
    let resolveYamada: ((value: { term: string; count: number; occurrences: never[] }) => void) | undefined;
    (api.fetchOccurrences as unknown as ReturnType<typeof vi.fn>).mockImplementation((term: string) => {
      if (term === "です") return Promise.resolve({ term, count: 2, occurrences: [] });
      return new Promise((resolve) => {
        resolveYamada = resolve;
      });
    });
    const user = userEvent.setup();
    await renderGlossary();
    await waitFor(() => expect(screen.getByTestId("glossary-grep-count-です").textContent).toBe("2"));

    await user.click(screen.getByTestId("glossary-row-です"));
    await user.clear(screen.getByTestId("glossary-target-です"));
    await user.type(screen.getByTestId("glossary-target-です"), "新译法");
    await user.tab();
    await waitFor(() => expect(screen.getByTestId("glossary-dirty-count").textContent).toContain("1"));

    resolveYamada?.({ term: "山田", count: 5, occurrences: [] });
    await waitFor(() => expect(screen.getAllByTestId(/^glossary-row-/)[0].getAttribute("data-testid")).toBe("glossary-row-山田"));
    expect(screen.getByTestId("glossary-row-です").className).toContain("bg-accent/10");
    expect(screen.getByTestId("glossary-dirty-count").textContent).toContain("1");
  });
});
