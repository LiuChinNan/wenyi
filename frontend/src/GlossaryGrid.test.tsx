// 术语审查 grid（定）行为测试：编辑产 dirty、type 白名单外拦截、save 调 fix、409 留草稿。
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "./App";
import type { GlossaryListPayload } from "./types";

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
        status: "ok",
        provenance: "human",
        keep: false,
        verdict: "keep",
        reason: "",
        open_conflict_count: 0,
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
        open_conflict_count: 0,
      },
    ],
    grep_counts_available: true,
    grep_counts: { "です": 3, "山田": 8 },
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
    submitGlossaryConfirm: vi.fn().mockResolvedValue(fixResult),
    submitGlossaryUnconfirm: vi.fn().mockResolvedValue(fixResult),
    submitGlossaryRetire: vi.fn().mockResolvedValue({ status: "applied", term: "です", revision: "rev-g1" }),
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
    (api.submitGlossaryFix as unknown as ReturnType<typeof vi.fn>).mockRejectedValueOnce(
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

  it("待裁決詞只顯示處理衝突，裁決後維持 keep=0 並移到下一列", async () => {
    const user = userEvent.setup();
    const fetchGlossary = api.fetchGlossary as unknown as ReturnType<typeof vi.fn>;
    const payload = await fetchGlossary() as GlossaryListPayload;
    fetchGlossary.mockResolvedValueOnce({
      ...payload,
      terms: payload.terms.map((term) => term.source === "です" ? { ...term, status: "ok", keep: false, open_conflict_count: 2 } : term),
    });
    await renderGlossary();
    await user.click(screen.getByTestId("glossary-row-です"));
    expect(screen.getByTestId("glossary-selection-state").textContent).toContain("待裁決 2 筆");
    expect(screen.getByTestId("glossary-resolve")).toBeTruthy();
    expect(screen.queryByTestId("glossary-confirm")).toBeNull();

    fetchGlossary.mockResolvedValueOnce({
      ...payload,
      glossary_revision: "rev-g1",
      terms: payload.terms.map((term) => term.source === "です" ? { ...term, keep: false, open_conflict_count: 0 } : term),
    });
    await user.click(screen.getByTestId("glossary-resolve"));
    await waitFor(() => {
      expect(api.submitGlossaryResolve).toHaveBeenCalledWith("です", "推荐译法", "rev-g0");
      expect(screen.getByTestId("glossary-row-山田").className).toContain("bg-accent/10");
      expect(screen.getByTestId("glossary-selection-announcement").textContent).toContain("山田");
      expect(document.activeElement).toBe(screen.getByTestId("glossary-row-山田"));
    });
    await user.selectOptions(screen.getByTestId("glossary-filter-confirmation"), "all");
    expect(screen.getByTestId("glossary-keep-です").textContent).toBe("否");
  });

  it("研議異譯刷新後仍在預設工作隊列，可選中處理衝突", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    const fetchGlossary = api.fetchGlossary as unknown as ReturnType<typeof vi.fn>;
    const payload = await fetchGlossary() as GlossaryListPayload;
    const refineConflict = {
      ...payload.terms[0],
      source: "研議異譯",
      target: "既有譯法",
      status: "conflict",
      keep: true,
      open_conflict_count: 1,
    };
    fetchGlossary.mockResolvedValueOnce({
      ...payload,
      count: payload.count + 1,
      terms: [...payload.terms, refineConflict],
    });
    await user.click(screen.getByTestId("glossary-refresh"));

    await waitFor(() => expect(screen.getByTestId("glossary-row-研議異譯")).toBeTruthy());
    await user.click(screen.getByTestId("glossary-row-研議異譯"));
    expect(screen.getByTestId("glossary-selection-state").textContent).toContain("待裁決 1 筆");
    expect(screen.getByTestId("glossary-resolve")).toBeTruthy();
  });

  it("未決=0 時只顯示確認／取消確認；點擊只走 confirm/unconfirm 端點", async () => {
    const user = userEvent.setup();
    const fetchGlossary = api.fetchGlossary as unknown as ReturnType<typeof vi.fn>;
    const payload = await fetchGlossary() as GlossaryListPayload;
    fetchGlossary.mockResolvedValueOnce({
      ...payload,
      terms: payload.terms.map((term) => term.source === "です" ? { ...term, keep: false, open_conflict_count: 0 } : term),
    });
    await renderGlossary();
    await user.click(screen.getByTestId("glossary-row-です"));
    // 確認後 keep=true 會離開預設 unconfirmed 視圖 → 切 all 讓詞持續可見可斷言
    await user.selectOptions(screen.getByTestId("glossary-filter-confirmation"), "all");
    expect(screen.getByTestId("glossary-selection-state").textContent).toContain("待確認");
    expect(screen.getByTestId("glossary-confirm")).toBeTruthy();
    expect(screen.queryByTestId("glossary-resolve")).toBeNull();
    expect(screen.queryByTestId("glossary-unconfirm")).toBeNull();

    fetchGlossary.mockResolvedValueOnce({
      ...payload,
      terms: payload.terms.map((term) => term.source === "です" ? { ...term, keep: true, open_conflict_count: 0 } : term),
    });
    await user.click(screen.getByTestId("glossary-confirm"));
    await waitFor(() => {
      expect(api.submitGlossaryConfirm).toHaveBeenCalledWith("です", "rev-g0");
      // AC6：成功後選中移到下一個可見詞（山田 keep=0 → 待確認）
      expect(screen.getByTestId("glossary-keep-です").textContent).toBe("是");
      expect(screen.getByTestId("glossary-selection-announcement").textContent).toContain("山田");
    });
    // 取消確認：重新選中已確認的 です → 只顯示取消確認
    await user.click(screen.getByTestId("glossary-row-です"));
    expect(screen.getByTestId("glossary-selection-state").textContent).toContain("已確認");
    expect(screen.getByTestId("glossary-unconfirm")).toBeTruthy();
    expect(screen.queryByTestId("glossary-confirm")).toBeNull();
    fetchGlossary.mockResolvedValueOnce({
      ...payload,
      terms: payload.terms.map((term) => term.source === "です" ? { ...term, keep: false, open_conflict_count: 0 } : term),
    });
    await user.click(screen.getByTestId("glossary-unconfirm"));
    await waitFor(() => {
      expect(api.submitGlossaryUnconfirm).toHaveBeenCalledWith("です", "rev-g0");
      expect(screen.getByTestId("glossary-keep-です").textContent).toBe("否");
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

  it("默认按 CSV batch grep_count 降序排列，列表不发逐词 occurrence 请求", async () => {
    await renderGlossary();

    await waitFor(() => {
      const rows = screen.getAllByTestId(/^glossary-row-/);
      expect(rows.map((row) => row.getAttribute("data-testid"))).toEqual([
        "glossary-row-山田",
        "glossary-row-です",
      ]);
    });
    expect(screen.getByTestId("glossary-sort-grep_count").textContent).toContain("命中数 ↓");
    expect(screen.getByTestId("glossary-grep-count-山田").textContent).toBe("8");
    expect(screen.getByTestId("glossary-grep-count-です").textContent).toBe("3");
    expect(api.fetchOccurrences).not.toHaveBeenCalled();
  });

  it("待审筛选以 keep 为准，独立于 verdict", async () => {
    (api.fetchGlossary as unknown as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      pair: "ja->zh-Hant",
      count: 2,
      glossary_revision: "rev-g0",
      grep_counts_available: true,
      grep_counts: { "です": 3, "山田": 8 },
      terms: [
        {
          source: "です", target: "推荐译法", reading: "ヨノ", type: "TERM", type_secondary: "", gender: "",
          aliases: [], first_chapter: 1, note: "", status: "ok", provenance: "human", keep: false, verdict: "keep", reason: "",
        },
        {
          source: "山田", target: "山田", reading: "ヤマダ", type: "PERSON", type_secondary: "", gender: "男",
          aliases: [], first_chapter: 2, note: "", status: "ok", provenance: "human", keep: true, verdict: "noise", reason: "",
        },
      ],
    });
    const user = userEvent.setup();
    await renderGlossary();

    expect(screen.getByTestId("glossary-row-です")).toBeTruthy();
    expect(screen.queryByTestId("glossary-row-山田")).toBeNull();
    await user.selectOptions(screen.getByTestId("glossary-filter-confirmation"), "confirmed");
    expect(screen.queryByTestId("glossary-row-です")).toBeNull();
    expect(screen.getByTestId("glossary-row-山田")).toBeTruthy();
  });

  it("没有 CSV count 时灰显未知值和 export 提示", async () => {
    (api.fetchGlossary as unknown as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      pair: "ja->zh-Hant",
      count: 1,
      glossary_revision: "rev-g0",
      grep_counts_available: false,
      grep_counts: {},
      terms: [{
        source: "です", target: "推荐译法", reading: "ヨノ", type: "TERM", type_secondary: "", gender: "",
        aliases: [], first_chapter: 1, note: "", status: "ok", provenance: "human", keep: false, verdict: "keep", reason: "",
      }],
    });
    await renderGlossary();

    const tooltip = "trans-novel glossary export <input>";
    const countCell = screen.getByTestId("glossary-grep-count-です");
    expect(countCell.textContent).toBe("—");
    expect(countCell.className).toContain("text-ink/35");
    expect(countCell.getAttribute("title")).toBe(tooltip);
    expect(screen.getAllByTitle(tooltip)).toHaveLength(2);
  });

  it("连续选中和 refresh 的新 count 都不改变冻结行序", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    const before = screen.getAllByTestId(/^glossary-row-/).map((row) => row.dataset.testid);
    for (let count = 0; count < 10; count += 1) {
      await user.click(screen.getByTestId(before[0]!));
    }
    expect(screen.getAllByTestId(/^glossary-row-/).map((row) => row.dataset.testid)).toEqual(before);

    const fetchGlossary = api.fetchGlossary as unknown as ReturnType<typeof vi.fn>;
    const payload = await fetchGlossary() as GlossaryListPayload;
    fetchGlossary.mockResolvedValueOnce({ ...payload, grep_counts: { "です": 99, "山田": 1 } });
    await user.click(screen.getByTestId("glossary-refresh"));
    await waitFor(() => expect(screen.getByTestId("glossary-grep-count-です").textContent).toBe("99"));
    expect(screen.getAllByTestId(/^glossary-row-/).map((row) => row.dataset.testid)).toEqual(before);
  });

  it("迟到的旧筛选响应不覆盖最新列表", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    const fetchGlossary = api.fetchGlossary as unknown as ReturnType<typeof vi.fn>;
    const payload = await fetchGlossary() as GlossaryListPayload;
    let resolveOld: ((value: GlossaryListPayload) => void) | undefined;
    fetchGlossary
      .mockImplementationOnce(() => new Promise<GlossaryListPayload>((resolve) => { resolveOld = resolve; }))
      .mockResolvedValueOnce(payload);

    await user.selectOptions(screen.getByTestId("glossary-filter-status"), "conflict");
    await user.selectOptions(screen.getByTestId("glossary-filter-status"), "ok");
    await waitFor(() => expect(screen.getByTestId("glossary-row-です")).toBeTruthy());

    resolveOld?.({ ...payload, terms: [{ ...payload.terms[0], source: "旧 conflict", status: "conflict" }] });
    await waitFor(() => expect(screen.getByTestId("glossary-row-です")).toBeTruthy());
    expect(screen.queryByTestId("glossary-row-旧 conflict")).toBeNull();
  });

  it("退役操作只在选中词工具条：确认后调 retire 端点，行离开待审视图", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const fetchGlossary = api.fetchGlossary as unknown as ReturnType<typeof vi.fn>;
    const payload = await fetchGlossary() as GlossaryListPayload;
    // 下一次重拉只剩山田（です已 retired）→ 行离开视图
    fetchGlossary.mockResolvedValueOnce({ ...payload, terms: payload.terms.filter((t) => t.source !== "です") });
    expect(screen.queryByTestId("glossary-retire-です")).toBeNull();
    await user.click(screen.getByTestId("glossary-row-です"));
    await user.click(screen.getByTestId("glossary-retire-selected"));
    const submitRetire = api.submitGlossaryRetire as unknown as ReturnType<typeof vi.fn>;
    await waitFor(() => expect(submitRetire).toHaveBeenCalledWith("です", "rev-g0"));
    await waitFor(() => expect(screen.queryByTestId("glossary-row-です")).toBeNull());
    expect(screen.getByTestId("glossary-row-山田")).toBeTruthy();
    (window.confirm as unknown as ReturnType<typeof vi.fn>).mockRestore();
  });

  it("退役行：取消确认不发请求", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    vi.spyOn(window, "confirm").mockReturnValue(false);
    await user.click(screen.getByTestId("glossary-row-です"));
    await user.click(screen.getByTestId("glossary-retire-selected"));
    expect(api.submitGlossaryRetire as unknown as ReturnType<typeof vi.fn>).not.toHaveBeenCalled();
    expect(screen.getByTestId("glossary-row-です")).toBeTruthy();
    (window.confirm as unknown as ReturnType<typeof vi.fn>).mockRestore();
  });

  it("退役行：409 置 stale 标记", async () => {
    const user = userEvent.setup();
    await renderGlossary();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    (api.submitGlossaryRetire as unknown as ReturnType<typeof vi.fn>).mockRejectedValueOnce(
      new (api.ApiError as unknown as new (s: number, m: string) => api.ApiError)(409, "stale"),
    );
    await user.click(screen.getByTestId("glossary-row-です"));
    await user.click(screen.getByTestId("glossary-retire-selected"));
    await waitFor(() => expect(screen.getByTestId("glossary-stale-flag")).toBeTruthy());
    // 行仍在（未刷新），草稿模型不受影响
    expect(screen.getByTestId("glossary-row-です")).toBeTruthy();
    (window.confirm as unknown as ReturnType<typeof vi.fn>).mockRestore();
  });
});
