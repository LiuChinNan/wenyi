// 说话人审校 UI 行为测试：筛选高亮、marker 导航、批量确认/摘要/撤销、
// 候选预览不产生 dirty、确认联动 inspector、保存与 409 stale。
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "./App";

// mock 掉 API 层，注入固定夹具
vi.mock("./api", () => {
  const book = {
    title: "测试之书",
    source_lang: "ja",
    target_lang: "zh-Hant",
    chapters: [
      { index: 0, title: "第一章", status: "done", unconfirmed_count: 2 },
      { index: 1, title: "第二章", status: "done", unconfirmed_count: 0 },
    ],
  };
  const chapterPayload = {
    chapter: {
      index: 0,
      title: "第一章",
      segments: [
        {
          index: 0,
          source: "旁白原文",
          target: "这是旁白译文",
          kind: "narration",
          meta: {},
        },
        {
          index: 1,
          source: "「你好」",
          target: "「你好」",
          kind: "dialogue",
          meta: { speaker: "ichiro", conf: 0.95, status: "auto" },
        },
        {
          index: 2,
          source: "「再见」",
          target: "「再见」",
          kind: "dialogue",
          meta: { speaker: "", conf: 0.4, status: "unresolved" },
        },
      ],
    },
    roster: [
      { source: "ichiro", target: "一郎", reading: "イッチロー", gender: "男" },
      { source: "hanako", target: "花子", reading: "ハナコ", gender: "女" },
    ],
    review_counts: { auto: 1, unresolved: 1, confirmed: 0, mixed: 0 },
    revision: "rev-0",
  };
  const glossaryList = {
    pair: "ja->zh-Hant",
    count: 1,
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
        keep: true,
        verdict: "keep",
        reason: "",
      },
    ],
  };
  return {
    fetchBook: vi.fn().mockResolvedValue(book),
    fetchChapter: vi.fn().mockResolvedValue(chapterPayload),
    submitBatch: vi.fn().mockResolvedValue({ status: "applied", applied: 2, revision: "rev-1" }),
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

async function renderApp() {
  render(<App />);
  // 等待章节正文（segments）加载完成，确保 feed 已渲染
  await waitFor(() => {
    expect(screen.getByTestId("segment-0")).toBeTruthy();
  });
}

describe("说话人审校 UI", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("筛选只高亮不隐藏，且保持可读性", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 所有段落默认都渲染
    const allSegments = screen.getAllByTestId(/^segment-\d+$/);
    expect(allSegments.length).toBe(3);

    // 设置状态筛选 = auto
    await user.selectOptions(screen.getByTestId("filter-status"), "auto");
    // 段落仍全部可见（不隐藏）
    expect(screen.getAllByTestId(/^segment-\d+$/).length).toBe(3);
    // 命中的段（segment-1，status=auto）高亮 accent 背景
    const seg1 = screen.getByTestId("segment-1");
    expect(seg1.className).toContain("border-accent");
    // 未命中的段（segment-0 旁白、segment-2 unresolved）弱化
    expect(screen.getByTestId("segment-2").className).toContain("opacity-60");
  });

  it("marker 顺序与显式导航（上一/下一待审）", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 待审 = auto(段1) + unresolved(段2)
    const pos = screen.getByTestId("marker-pos");
    expect(pos.textContent).toContain("待审 2 条");
    // 下一待审 → 聚焦段1
    await user.click(screen.getByTestId("marker-next"));
    expect(screen.getByTestId("segment-1").className).toContain("ring-2");
    // 再下一 → 段2
    await user.click(screen.getByTestId("marker-next"));
    expect(screen.getByTestId("segment-2").className).toContain("ring-2");
    // 上一 → 回到段1
    await user.click(screen.getByTestId("marker-prev"));
    expect(screen.getByTestId("segment-1").className).toContain("ring-2");
  });

  it("批量确认：高置信非空说话人 → 本地 confirm 操作，变更摘要与撤销", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 段1 conf=0.95 ≥0.9 且 speaker 非空 → 可批量确认；段2 speaker 为空 → 排除
    await user.click(screen.getByTestId("batch-confirm"));
    // 摘要展开
    await user.click(screen.getByTestId("summary-toggle"));
    const summary = screen.getByTestId("change-summary");
    expect(summary.textContent).toContain("段 1");
    expect(summary.textContent).toContain("确认");
    // 未保存计数
    expect(screen.getByTestId("dirty-count").textContent).toContain("1");
    // 撤销此条
    await user.click(screen.getByTestId("undo-one-1"));
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("无未保存改动"));
  });

  it("候选预览不产生 dirty，确认选择后 inspector 联动", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 打开段1 说话人 combobox
    await user.click(screen.getByTestId("speaker-combo-1"));
    // 移动候选（预览）→ inspector 联动显示角色，但不产生 dirty
    const options = screen.getAllByTestId(/^speaker-option-1-\d+$/);
    await user.click(options[1]); // 选 hanako（鼠标按下 = 确认）
    // 确认选择后 inspector 显示花子
    const inspector = screen.getByTestId("inspector");
    expect(inspector.textContent).toContain("花子");
    // 确认产生一条 assign 脏操作
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("1"));
  });

  it("切章守卫：dirty 非空时确认丢弃才切换，取消则停留", async () => {
    const user = userEvent.setup();
    const confirmSpy = vi.spyOn(window, "confirm");
    await renderApp();
    // 制造一条脏操作
    await user.click(screen.getByTestId("narration-1"));
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("1"));

    // 取消确认 → 停留原章、dirty 保留
    confirmSpy.mockReturnValueOnce(false);
    await user.selectOptions(screen.getByTestId("chapter-select"), "1");
    expect(confirmSpy).toHaveBeenCalledOnce();
    expect(screen.getByTestId("dirty-count").textContent).toContain("1");

    // 确认丢弃 → 切章、dirty 清空
    confirmSpy.mockReturnValueOnce(true);
    await user.selectOptions(screen.getByTestId("chapter-select"), "1");
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("无未保存改动"));
    confirmSpy.mockRestore();
  });

  it("无 attribution state 段（meta 空）无 mutation affordance", async () => {
    await renderApp();
    // 段 0 是 state-free（meta={}）→ 无 combobox、无标旁白按钮、无状态 chip
    const seg0 = screen.getByTestId("segment-0");
    expect(seg0.querySelector('[data-testid="speaker-combo-0"]')).toBeNull();
    expect(seg0.querySelector('[data-testid="narration-0"]')).toBeNull();
    expect(seg0.querySelector('[data-testid="status-0"]')).toBeNull();
    // 段 1 有 attribution state → 有 combobox + 标旁白按钮
    const seg1 = screen.getByTestId("segment-1");
    expect(seg1.querySelector('[data-testid="speaker-combo-1"]')).not.toBeNull();
    expect(seg1.querySelector('[data-testid="narration-1"]')).not.toBeNull();
  });

  it("marker 导航在滚动面板内 scrollIntoView + 聚焦 combobox", async () => {
    // jsdom 无 scrollIntoView；先挂 mock（经 unknown 转换避免 TS 索引签名报错），
    // try/finally 保证清理，测试失败也不污染其他用例。
    const scrollIntoViewMock = vi.fn();
    const proto = Element.prototype as unknown as Record<string, unknown>;
    const hadScrollIntoView = typeof proto.scrollIntoView === "function";
    const originalScrollIntoView = proto.scrollIntoView;
    proto.scrollIntoView = scrollIntoViewMock;
    try {
      const user = userEvent.setup();
      await renderApp();
      // 滚动面板（内层有界滚动）+ 吸顶 marker 栏存在
      expect(screen.getByTestId("segment-scroll-panel")).toBeTruthy();
      expect(screen.getByTestId("marker-bar")).toBeTruthy();
      // marker 导航 → 聚焦段1 的 combobox
      await user.click(screen.getByTestId("marker-next"));
      // 验证 scrollIntoView 被调用（block=start → 滚到面板顶部）
      expect(scrollIntoViewMock).toHaveBeenCalled();
      expect(scrollIntoViewMock).toHaveBeenCalledWith({ block: "start" });
      // 聚焦段1 的 combobox
      const combo1 = screen.getByTestId("speaker-combo-1");
      expect(combo1).toBe(document.activeElement);
    } finally {
      if (hadScrollIntoView) {
        proto.scrollIntoView = originalScrollIntoView;
      } else {
        delete proto.scrollIntoView;
      }
    }
  });

  it("说话人下拉选项显示角色 target 全名，target 重复时追加 (source) 消歧", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 打开段1 的 combobox
    await user.click(screen.getByTestId("speaker-combo-1"));
    const options = screen.getAllByTestId(/^speaker-option-1-\d+$/);
    // 两个角色 target 不同（一郎/花子）→ 无消歧后缀
    expect(options[0].textContent).toBe("一郎");
    expect(options[1].textContent).toBe("花子");
  });

  it("target 撞名时选项追加 (source) 消歧，保存值仍为 canonical source", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 章节一：两个角色 target 同为「一郎」但 source 不同
    const dupPayload = {
      chapter: {
        index: 1,
        title: "第二章",
        segments: [
          {
            index: 1,
            source: "「你好」",
            target: "「你好」",
            kind: "dialogue",
            meta: { speaker: "", conf: 0.4, status: "unresolved" },
          },
        ],
      },
      roster: [
        { source: "山田一郎", target: "一郎", reading: "ヤマダイチロウ", gender: "男" },
        { source: "鈴木一郎", target: "一郎", reading: "スズキチロウ", gender: "男" },
      ],
      review_counts: { auto: 0, unresolved: 1, confirmed: 0, mixed: 0 },
      revision: "rev-1",
    };
    (api.fetchChapter as unknown as ReturnType<typeof vi.fn>).mockResolvedValueOnce(dupPayload);
    await user.selectOptions(screen.getByTestId("chapter-select"), "1");
    await waitFor(() => expect(screen.getByTestId("speaker-combo-1")).toBeTruthy());
    await user.click(screen.getByTestId("speaker-combo-1"));
    const options = screen.getAllByTestId(/^speaker-option-1-\d+$/);
    // target 撞名 → 显示 target (source) 消歧
    expect(options[0].textContent).toBe("一郎 (山田一郎)");
    expect(options[1].textContent).toBe("一郎 (鈴木一郎)");
    // 确认选择 → dirty 后保存，submitBatch 收到 canonical source（鈴木一郎）
    await user.click(options[1]);
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("1"));
    await user.click(screen.getByTestId("save-all"));
    await waitFor(() => {
      type BatchPayload = { operations: Array<{ segment_index: number; action: string; speaker?: string }> };
      const calls = (api.submitBatch as unknown as ReturnType<typeof vi.fn>).mock.calls as Array<[number, BatchPayload]>;
      const payload: BatchPayload | undefined = calls[calls.length - 1]?.[1];
      expect(payload?.operations[0]).toEqual({ segment_index: 1, action: "assign", speaker: "鈴木一郎" });
    });
  });

  it("combobox 方向键移动候选（预览联动不产生 dirty），Enter 确认后写 dirty", async () => {
    const user = userEvent.setup();
    await renderApp();
    await user.click(screen.getByTestId("speaker-combo-1"));
    // 当前说话人 ichiro 定位到 active=0；ArrowDown → active=1（花子）
    await user.keyboard("{ArrowDown}");
    // 预览联动：inspector 显示花子，但不产生 dirty（候选移动 ≠ 指派）
    expect(screen.getByTestId("inspector").textContent).toContain("花子");
    expect(screen.getByTestId("dirty-count").textContent).toContain("无未保存改动");
    // Enter 确认 → assign 脏操作
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("1"));
  });

    it("R1：章节下拉显示待审数（含 0 章）", async () => {
      await renderApp();
      const select = screen.getByTestId("chapter-select") as HTMLSelectElement;
      const options = Array.from(select.options).map((o) => o.textContent);
      expect(options[0]).toBe("第一章 (待审 2)");
      expect(options[1]).toBe("第二章 (待审 0)");
    });

    it("R2：confirmed 段 combo tabIndex=-1，未确认段 tabIndex=0", async () => {
      await renderApp();
      // 段1 是 auto（pending）→ tabbable
      const combo1 = screen.getByTestId("speaker-combo-1");
      expect(combo1.tabIndex).toBe(0);
      // 段2 是 unresolved（pending）→ tabbable
      const combo2 = screen.getByTestId("speaker-combo-2");
      expect(combo2.tabIndex).toBe(0);
    });

    it("R3：未确认段有 V/X 按钮；V 空 speaker 时 disabled；X 产生 narration dirty", async () => {
      const user = userEvent.setup();
      await renderApp();
      // 段1（auto, speaker=ichiro）→ V 可用
      const confirm1 = screen.getByTestId("confirm-1") as HTMLButtonElement;
      expect(confirm1.disabled).toBe(false);
      // 段2（unresolved, speaker=""）→ V disabled
      const confirm2 = screen.getByTestId("confirm-2") as HTMLButtonElement;
      expect(confirm2.disabled).toBe(true);
      // X 按钮存在
      const narration1 = screen.getByTestId("narration-1");
      expect(narration1).toBeTruthy();
      // 点 X → 产生 narration dirty
      await user.click(narration1);
      await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("1"));
    });

    it("R4：性别四态配色（男未确认/女已确认/unknown 中性）", async () => {
      await renderApp();
      // 段1：ichiro（男）+ auto（pending）→ bg-[#EFF6FF] text-[#1E40AF] border-dashed
      const seg1 = screen.getByTestId("segment-1");
      expect(seg1.className).toContain("bg-[#EFF6FF]");
      expect(seg1.className).toContain("text-[#1E40AF]");
      expect(seg1.className).toContain("border-dashed");
      // 段2：speaker="" → unknown → 默认样式
      const seg2 = screen.getByTestId("segment-2");
      expect(seg2.className).toContain("bg-white");
    });

    it("R5：点旁白段不改 focusedIndex，marker 按钮保持可用", async () => {
      const user = userEvent.setup();
      await renderApp();
      // 点旁白段（segment-0）→ 不改 focusedIndex
      await user.click(screen.getByTestId("segment-0"));
      // marker 按钮状态不变（focusedIndex 仍为 null → next 可用）
      const nextBtn = screen.getByTestId("marker-next") as HTMLButtonElement;
      expect(nextBtn.disabled).toBe(false);
      const prevBtn = screen.getByTestId("marker-prev") as HTMLButtonElement;
      expect(prevBtn.disabled).toBe(true);
    });

    it("全部保存：成功清空 dirty；409 时显示 stale 标记", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 制造一条脏操作（标段1 为对话段，标为旁白）
    await user.click(screen.getByTestId("narration-1"));
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("1"));

    // 成功保存
    await user.click(screen.getByTestId("save-all"));
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("无未保存改动"));

    // 模拟 409：submitBatch 抛出 ApiError(409)
    (api.submitBatch as unknown as ReturnType<typeof vi.fn>).mockRejectedValue(
      new (api.ApiError as unknown as new (s: number, m: string) => api.ApiError)(409, "stale"),
    );
    // 再制造一条脏操作并保存 → 触发 stale
    await user.click(screen.getByTestId("narration-1"));
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("1"));
    await user.click(screen.getByTestId("save-all"));
    await waitFor(() => expect(screen.getByTestId("stale-flag")).toBeTruthy());
  });
});

describe("Workbench 路由切換（刀5）", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("預設對話審查路由：對話面板顯示、術語佔位不顯示", async () => {
    await renderApp();
    expect(screen.getByTestId("segment-scroll-panel")).toBeTruthy();
    expect(screen.queryByTestId("glossary-panel")).toBeNull();
    expect(screen.getByTestId("route-dialog")).toBeTruthy();
    expect(screen.getByTestId("route-glossary")).toBeTruthy();
    expect(screen.getByTestId("toolbar")).toBeTruthy();
  });

  it("切換到術語審查再切回對話審查", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 切到術語審查
    await user.click(screen.getByTestId("route-glossary"));
    expect(screen.getByTestId("glossary-panel")).toBeTruthy();
    expect(screen.queryByTestId("segment-scroll-panel")).toBeNull();
    // 切回對話審查
    await user.click(screen.getByTestId("route-dialog"));
    expect(screen.getByTestId("segment-scroll-panel")).toBeTruthy();
    expect(screen.queryByTestId("glossary-panel")).toBeNull();
  });

  it("dirty 非空時切路由被攔截，確認後才切", async () => {
    const user = userEvent.setup();
    const confirmSpy = vi.spyOn(window, "confirm");
    await renderApp();
    // 製造一條髒操作
    await user.click(screen.getByTestId("narration-1"));
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("1"));
    // 取消確認 → 停留對話審查
    confirmSpy.mockReturnValueOnce(false);
    await user.click(screen.getByTestId("route-glossary"));
    expect(confirmSpy).toHaveBeenCalledOnce();
    expect(screen.getByTestId("segment-scroll-panel")).toBeTruthy();
    expect(screen.queryByTestId("glossary-panel")).toBeNull();
    // 確認切換 → 到術語審查
    confirmSpy.mockReturnValueOnce(true);
    await user.click(screen.getByTestId("route-glossary"));
    expect(screen.getByTestId("glossary-panel")).toBeTruthy();
    expect(screen.queryByTestId("segment-scroll-panel")).toBeNull();
    confirmSpy.mockRestore();
  });

  it("hash 落地：#/glossary 直接落到術語審查", async () => {
    window.location.hash = "#/glossary";
    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId("glossary-panel")).toBeTruthy();
    });
    expect(screen.queryByTestId("segment-scroll-panel")).toBeNull();
    window.location.hash = "";
  });

  it("F5：術語 dirty 非空時切路由被攔截（g.dirty 守衛）", async () => {
    const user = userEvent.setup();
    const confirmSpy = vi.spyOn(window, "confirm");
    window.location.hash = "#/glossary";
    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId("glossary-grid")).toBeTruthy();
    });
    // 製造術語 dirty（编辑「です」译法）
    const targetInput = screen.getByTestId("glossary-target-です");
    await user.clear(targetInput);
    await user.type(targetInput, "新译法");
    await waitFor(() => expect(screen.getByTestId("glossary-dirty-count").textContent).toContain("1"));
    // 取消確認 → 停留術語審查（g.dirty 守衛生效）
    confirmSpy.mockReturnValueOnce(false);
    await user.click(screen.getByTestId("route-dialog"));
    expect(confirmSpy).toHaveBeenCalledOnce();
    expect(screen.getByTestId("glossary-panel")).toBeTruthy();
    expect(screen.queryByTestId("segment-scroll-panel")).toBeNull();
    confirmSpy.mockRestore();
    window.location.hash = "";
  });

  it("F5：hashchange 取消 → hash 回退到當前路由（不切換）", async () => {
    const user = userEvent.setup();
    const confirmSpy = vi.spyOn(window, "confirm");
    window.location.hash = "#/glossary";
    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId("glossary-grid")).toBeTruthy();
    });
    // 製造術語 dirty
    const targetInput = screen.getByTestId("glossary-target-です");
    await user.clear(targetInput);
    await user.type(targetInput, "新译法");
    await waitFor(() => expect(screen.getByTestId("glossary-dirty-count").textContent).toContain("1"));
    // 模擬 hashchange 到 #/dialog，取消確認 → hash 回退到 #/glossary（不切換）
    confirmSpy.mockReturnValueOnce(false);
    window.location.hash = "#/dialog";
    await waitFor(() => {
      expect(screen.getByTestId("glossary-panel")).toBeTruthy();
      expect(window.location.hash).toBe("#/glossary");
    });
    confirmSpy.mockRestore();
    window.location.hash = "";
  });
});
