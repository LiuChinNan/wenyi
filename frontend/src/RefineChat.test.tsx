// 术语研议 chat（研）行为测试：research 不触发 apply、confirm 调 apply、冲突渲染。
import type { ReactElement } from "react";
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
  const proposal = {
    source: "です",
    target: "推荐译法",
    reading: "ヨノ",
    type: "TERM",
    subtype: "",
    gender: "unknown",
    aliases: ["です"],
    note: "冷静主角",
    rationale: "主角冷静特质，建议保留",
  };
  const refineResearchRes = { status: "proposed", term: "です", proposal };
  const refineApplyRes = {
    status: "applied",
    term: "です",
    upsert_result: "updated",
    keep_set: true,
    note_truncated: false,
    revision: "rev-g1",
  };
  const conflicts = {
    term: "です",
    count: 2,
    conflicts: [
      { id: 1, source: "です", existing_target: "旧译法", proposed_target: "新译法", chapter: 1, note: "译法冲突", resolved: false, created_at: "2026-09-19T00:00:00" },
      { id: 2, source: "です", existing_target: "旧译法", proposed_target: "更优译法", chapter: 2, note: "已裁决", resolved: true, created_at: "2026-09-19T00:00:00" },
    ],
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
    refineResearch: vi.fn().mockResolvedValue(refineResearchRes),
    refineApply: vi.fn().mockResolvedValue(refineApplyRes),
    fetchConflicts: vi.fn().mockResolvedValue(conflicts),
    ApiError: class ApiError extends Error {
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
    },
  };
});

import * as api from "./api";

async function renderGlossaryAndSelect() {
  window.location.hash = "#/glossary";
  const renderResult = render(<App />);
  rerenderFn = renderResult.rerender;
  await waitFor(() => {
    expect(screen.getByTestId("glossary-grid")).toBeTruthy();
  });
  // 选一个术语（驱动 refine chat）
  await screen.getByTestId("glossary-row-です").click();
  await waitFor(() => {
    expect(screen.getByTestId("refine-chat")).toBeTruthy();
  });
}

// revision 变化驱动：fetchGlossary mock 改回新 revision 再点 glossary-refresh ——
// 模拟「无关写入后父层 refresh 同步新 glossaryRevision」的真实数据流（不重挂载）。
async function bumpRevision(revision: string) {
  const fetchGlossary = api.fetchGlossary as unknown as ReturnType<typeof vi.fn>;
  const payload = (await fetchGlossary()) as { glossary_revision: string };
  fetchGlossary.mockResolvedValue({ ...payload, glossary_revision: revision });
  await userEvent.click(screen.getByTestId("glossary-refresh"));
  await waitFor(() => {
    expect(screen.getByTestId("glossary-refresh")).toBeTruthy();
  });
}

let rerenderFn: (ui: ReactElement) => void = () => {};
void rerenderFn;

describe("术语研议 chat（研）", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.location.hash = "";
  });

  it("research 路径永不触发 apply", async () => {
    await renderGlossaryAndSelect();
    const user = userEvent.setup();
    await user.click(screen.getByTestId("refine-research-btn"));
    // 研究完成 → 提案卡出现
    await waitFor(() => {
      expect(screen.getByTestId("refine-proposal-card")).toBeTruthy();
    });
    // 研究路径只调 refineResearch，不调 refineApply
    expect(api.refineResearch).toHaveBeenCalledTimes(1);
    expect(api.refineApply).not.toHaveBeenCalled();
  });

  it("切换 source 后忽略迟到的 research proposal", async () => {
    const user = userEvent.setup();
    let resolveResearch: ((value: import("./types").RefineResearchResult) => void) | undefined;
    (api.refineResearch as unknown as ReturnType<typeof vi.fn>)
      .mockImplementationOnce(() => new Promise((resolve) => { resolveResearch = resolve; }));
    await renderGlossaryAndSelect();
    await user.click(screen.getByTestId("refine-research-btn"));
    await user.click(screen.getByTestId("glossary-row-ます"));
    resolveResearch?.({
      status: "proposed",
      term: "です",
      proposal: { source: "です", target: "推荐译法", reading: "ヨノ", type: "TERM", subtype: "", gender: "unknown", aliases: [], note: "", rationale: "旧词" },
    });
    await Promise.resolve();
    expect(screen.queryByTestId("refine-proposal-card")).toBeNull();
    expect(screen.getByTestId("refine-chat").textContent).toContain("ます");
  });

  it("confirm 调 refine/apply（proposal + confirm:true + revision）", async () => {
    await renderGlossaryAndSelect();
    const user = userEvent.setup();
    await user.click(screen.getByTestId("refine-research-btn"));
    await waitFor(() => {
      expect(screen.getByTestId("refine-proposal-card")).toBeTruthy();
    });
    await user.click(screen.getByTestId("refine-confirm"));
    await waitFor(() => {
      const calls = (api.refineApply as unknown as ReturnType<typeof vi.fn>).mock.calls as Array<unknown[]>;
      const [proposalArg, confirmArg, revisionArg] = calls[calls.length - 1];
      expect((proposalArg as { source: string }).source).toBe("です");
      expect(confirmArg).toBe(true);
      expect(revisionArg).toBe("rev-g0");
      // 应用结果渲染
      expect(screen.getByTestId("refine-result").textContent).toContain("upsert");
    });
  });

  it("冲突只读列表渲染", async () => {
    await renderGlossaryAndSelect();
    await waitFor(() => {
      expect(screen.getByTestId("refine-conflict-1")).toBeTruthy();
      expect(screen.getByTestId("refine-conflict-2")).toBeTruthy();
      expect(screen.getByTestId("refine-conflict-1").textContent).toContain("待裁决");
      expect(screen.getByTestId("refine-conflict-2").textContent).toContain("已裁决");
    });
  });

  it("无关写入（revision 变化）后提案卡保留 + stale 提示 + 确认仍可提交", async () => {
    await renderGlossaryAndSelect();
    const user = userEvent.setup();
    await user.click(screen.getByTestId("refine-research-btn"));
    await waitFor(() => {
      expect(screen.getByTestId("refine-proposal-card")).toBeTruthy();
    });
    // 模拟无关写入：父层 refresh 同步新 glossary revision（rev-g9）
    await bumpRevision("rev-g9");
    await waitFor(() => {
      expect(screen.getByTestId("refine-stale-hint")).toBeTruthy();
    });
    // 提案卡仍在
    expect(screen.getByTestId("refine-proposal-card")).toBeTruthy();
    // 确认按钮仍可点击（disabled 由 applying/mutationBlocked 控制，不含 stale）
    const confirmBtn = screen.getByTestId("refine-confirm") as HTMLButtonElement;
    expect(confirmBtn.disabled).toBe(false);
    await user.click(confirmBtn);
    await waitFor(() => {
      // 仍传当前（新）revision
      const calls = (api.refineApply as unknown as ReturnType<typeof vi.fn>).mock.calls as Array<unknown[]>;
      const [, , revisionArg] = calls[calls.length - 1];
      expect(revisionArg).toBe("rev-g9");
    });
  });

  it("自身 apply 成功后的 revision 变化不算 stale", async () => {
    await renderGlossaryAndSelect();
    const user = userEvent.setup();
    await user.click(screen.getByTestId("refine-research-btn"));
    await waitFor(() => {
      expect(screen.getByTestId("refine-proposal-card")).toBeTruthy();
    });
    // apply 成功返回新 revision rev-g1 → onApplied 触发父层 refresh 同步 rev-g1
    const fetchGlossary = api.fetchGlossary as unknown as ReturnType<typeof vi.fn>;
    const payload = (await fetchGlossary()) as { glossary_revision: string };
    fetchGlossary.mockResolvedValue({ ...payload, glossary_revision: "rev-g1" });
    await user.click(screen.getByTestId("refine-confirm"));
    await waitFor(() => {
      expect(screen.getByTestId("refine-result")).toBeTruthy();
    });
    // 不应出现 stale 提示（自己写入不算无关变更）
    expect(screen.queryByTestId("refine-stale-hint")).toBeNull();
  });

  it("upsert_result=conflict 显示冲突文案 + 仅写备注/别名次按钮", async () => {
    (api.refineApply as unknown as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      status: "applied",
      term: "です",
      upsert_result: "conflict",
      keep_set: true,
      note_truncated: false,
      revision: "rev-g1",
    });
    await renderGlossaryAndSelect();
    const user = userEvent.setup();
    await user.click(screen.getByTestId("refine-research-btn"));
    await waitFor(() => {
      expect(screen.getByTestId("refine-proposal-card")).toBeTruthy();
    });
    await user.click(screen.getByTestId("refine-confirm"));
    await waitFor(() => {
      expect(screen.getByTestId("refine-conflict-hint").textContent).toContain("未覆写");
      expect(screen.getByTestId("refine-conflict-hint").textContent).toContain("裁决");
    });
    // 次按钮：note_only:true 重发
    await user.click(screen.getByTestId("refine-note-only-btn"));
    await waitFor(() => {
      const calls = (api.refineApply as unknown as ReturnType<typeof vi.fn>).mock.calls as Array<unknown[]>;
      const last = calls[calls.length - 1];
      expect(last[3]).toBe(true); // noteOnly
    });
  });

  it("note_truncated 显示截断警告", async () => {
    (api.refineApply as unknown as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      status: "applied",
      term: "です",
      upsert_result: "unchanged",
      keep_set: true,
      note_truncated: true,
      revision: "rev-g1",
    });
    await renderGlossaryAndSelect();
    const user = userEvent.setup();
    await user.click(screen.getByTestId("refine-research-btn"));
    await waitFor(() => {
      expect(screen.getByTestId("refine-proposal-card")).toBeTruthy();
    });
    await user.click(screen.getByTestId("refine-confirm"));
    await waitFor(() => {
      expect(screen.getByTestId("refine-note-truncated").textContent).toContain("截断");
    });
  });

  it("apply 400 错误显示 status + code + 已记日志位点（09-28）", async () => {
    (api.refineApply as unknown as ReturnType<typeof vi.fn>).mockRejectedValueOnce(
      new api.ApiError(400, "missing_orig_spelling", "missing_orig_spelling", "2026-09-28T10:00:00+08:00"),
    );
    await renderGlossaryAndSelect();
    const user = userEvent.setup();
    await user.click(screen.getByTestId("refine-research-btn"));
    await waitFor(() => {
      expect(screen.getByTestId("refine-proposal-card")).toBeTruthy();
    });
    await user.click(screen.getByTestId("refine-confirm"));
    await waitFor(() => {
      const box = screen.getByTestId("refine-error");
      expect(box.textContent).toContain("400");
      expect(box.textContent).toContain("(missing_orig_spelling)");
      expect(box.textContent).toContain("已记日志 2026-09-28T10:00:00+08:00");
    });
  });

  it("旧错误（无 code/logTs）仍渲染原 message（兼容旧包回退）", async () => {
    (api.refineApply as unknown as ReturnType<typeof vi.fn>).mockRejectedValueOnce(
      new api.ApiError(400, "missing_orig_spelling"),
    );
    await renderGlossaryAndSelect();
    const user = userEvent.setup();
    await user.click(screen.getByTestId("refine-research-btn"));
    await waitFor(() => {
      expect(screen.getByTestId("refine-proposal-card")).toBeTruthy();
    });
    await user.click(screen.getByTestId("refine-confirm"));
    await waitFor(() => {
      const box = screen.getByTestId("refine-error");
      expect(box.textContent).toContain("missing_orig_spelling");
      expect(box.textContent).not.toContain("已记日志");
    });
  });
});
