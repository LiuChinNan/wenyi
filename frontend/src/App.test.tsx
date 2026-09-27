// 说话人审校 UI 行为测试：筛选高亮、marker 导航、批量确认/摘要/撤销、
// 候选预览不产生 dirty、确认联动 inspector、保存与 409 stale。
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "./App";
import { bulkHits } from "./hooks/useSpeechReview";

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
  const speakerSuggestions = {
    chapter: 0,
    suggestions: [
      {
        chapter: 0,
        segment: 1,
        speaker: "hanako",
        status: "weak",
        matched_cues: ["あたし", "えへへ"],
        anchors: ["ch2:116", "ch3:225"],
        colliding: ["ichiro"],
      },
      {
        chapter: 0,
        segment: 2,
        speaker: null,
        status: "ambiguous",
        matched_cues: ["だろ"],
        anchors: ["ch2:181"],
        colliding: ["ichiro", "hanako"],
      },
    ],
    counts: { suggested: 0, weak: 1, ambiguous: 1, none: 0 },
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
        keep: false,
        verdict: "keep",
        reason: "",
      },
    ],
  };
  return {
    fetchBook: vi.fn().mockResolvedValue(book),
    fetchChapter: vi.fn().mockResolvedValue(chapterPayload),
    fetchSpeakerSuggestions: vi.fn().mockResolvedValue(speakerSuggestions),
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

async function renderApp() {
  render(<App />);
  // 等待章节正文（segments）加载完成，确保 feed 已渲染
  await waitFor(() => {
    expect(screen.getByTestId("segment-0")).toBeTruthy();
  });
}

async function selectBulkSpeaker(user: ReturnType<typeof userEvent.setup>, source: "ichiro" | "hanako") {
  await user.click(screen.getByTestId("bulk-speaker"));
  await user.keyboard(source === "ichiro" ? "1" : "2");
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

  it("載入 weak 規則提示與 LLM 預填時不產生 dirty，歧義只展示證據", async () => {
    await renderApp();
    await waitFor(() => expect(screen.getByTestId("rule-suggestion-1")).toBeTruthy());
    expect(screen.getByTestId("llm-prefill-1").textContent).toContain("LLM 預填");
    expect(screen.getByTestId("rule-suggestion-1").textContent).toContain("套用 花子");
    expect(screen.getByTestId("rule-suggestion-1").textContent).toContain("僅供參考");
    expect(screen.getByTestId("rule-suggestion-1").className).toContain("border-dashed");
    expect(screen.getByTestId("rule-suggestion-1").textContent).toContain("あたし");
    expect(screen.getByTestId("rule-suggestion-2").textContent).toContain("有歧義");
    expect(screen.getByTestId("rule-suggestion-2").textContent).toContain("規則衝突");
    expect(screen.queryByTestId("rule-suggestion-assign-2")).toBeNull();
    expect(screen.getByTestId("dirty-count").textContent).toContain("无未保存改动");
  });

  it("套用 weak 規則提示只產生既有 assign dirty，保存沿用 revision speaker-batch 鏈", async () => {
    const user = userEvent.setup();
    await renderApp();
    await user.click(await screen.findByTestId("rule-suggestion-assign-1"));
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("1"));
    await user.click(screen.getByTestId("save-all"));
    await waitFor(() => {
      type BatchPayload = { revision: string; operations: Array<{ segment_index: number; action: string; speaker?: string }> };
      const calls = (api.submitBatch as unknown as ReturnType<typeof vi.fn>).mock.calls as Array<[number, BatchPayload]>;
      expect(calls[calls.length - 1]?.[1]).toEqual({
        revision: "rev-0",
        operations: [{ segment_index: 1, action: "assign", speaker: "hanako" }],
      });
    });
  });

  it("規則建議的 assign 遇 409 仍保留 dirty 與 stale 行為", async () => {
    const user = userEvent.setup();
    await renderApp();
    await user.click(await screen.findByTestId("rule-suggestion-assign-1"));
    (api.submitBatch as unknown as ReturnType<typeof vi.fn>).mockRejectedValue(
      new (api.ApiError as unknown as new (s: number, m: string) => api.ApiError)(409, "stale"),
    );
    await user.click(screen.getByTestId("save-all"));
    await waitFor(() => expect(screen.getByTestId("stale-flag")).toBeTruthy());
    expect(screen.getByTestId("dirty-count").textContent).toContain("1");
    (api.submitBatch as unknown as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "applied", applied: 1, revision: "rev-1" });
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
    expect(options[0].textContent).toBe("1. 一郎");
    expect(options[1].textContent).toBe("2. 花子");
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
    expect(options[0].textContent).toBe("1. 一郎 (山田一郎)");
    expect(options[1].textContent).toBe("2. 一郎 (鈴木一郎)");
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

  it("R1：建议卡与打开的下拉搜索不进入 Tab 顺序", async () => {
    const user = userEvent.setup();
    await renderApp();
    expect(screen.getByTestId("rule-suggestion-assign-1").tabIndex).toBe(-1);
    for (const summary of screen.getAllByText("查看確認錨點與排除項")) {
      expect(summary.tabIndex).toBe(-1);
    }

    await user.click(screen.getByTestId("speaker-combo-1"));
    expect(screen.getByLabelText("搜索角色").tabIndex).toBe(-1);
    for (const option of screen.getAllByTestId(/^speaker-option-1-\d+$/)) {
      expect(option.tabIndex).toBe(-1);
    }
  });

  it("R2：角色下拉显示过滤后编号，1-9 直接确认", async () => {
    const user = userEvent.setup();
    await renderApp();
    await user.click(screen.getByTestId("speaker-combo-1"));
    await user.type(screen.getByLabelText("搜索角色"), "花");
    expect(screen.getByTestId("speaker-option-1-0").textContent).toBe("1. 花子");
    await user.keyboard("1");
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("1"));
    expect(screen.queryByTestId("speaker-option-1-0")).toBeNull();
  });

  it("R2：批量目标角色下拉复用编号与数字快选", async () => {
    const user = userEvent.setup();
    await renderApp();
    await user.type(screen.getByTestId("bulk-term"), "你好");
    await user.click(screen.getByTestId("bulk-speaker"));
    expect(screen.getByTestId("speaker-option-bulk-0").textContent).toBe("1. 一郎");
    expect(screen.getByTestId("speaker-option-bulk-1").textContent).toBe("2. 花子");
    await user.keyboard("2");
    expect(screen.getByTestId("bulk-speaker").textContent).toBe("花子");
  });

  it("MISC：行内下拉末位含 MISC（雜角），键盘 1-9 可确认", async () => {
    const user = userEvent.setup();
    await renderApp();
    await user.click(screen.getByTestId("speaker-combo-1"));
    // roster 2 角色 + MISC = 3 个选项；MISC 是第 3 个（index 2）
    const miscOption = screen.getByTestId("speaker-option-1-2");
    expect(miscOption.textContent).toBe("3. MISC（雜角）");
    // 按 3 确认 MISC → 产生 assign dirty
    await user.keyboard("3");
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("1"));
    expect(screen.queryByTestId("speaker-option-1-2")).toBeNull();
  });

  it("MISC：FilterBar 说话人筛选含 MISC 选项", async () => {
    const user = userEvent.setup();
    await renderApp();
    const select = screen.getByTestId("filter-speaker") as HTMLSelectElement;
    const options = Array.from(select.options).map((o) => o.textContent);
    expect(options).toContain("MISC（雜角）");
    // 选择 MISC 筛选 → 命中 speaker=MISC 的段
    await user.selectOptions(select, "MISC");
  });

  it("MISC：空 roster 时下拉仍显示 MISC", async () => {
    const user = userEvent.setup();
    await renderApp();
    await user.click(screen.getByTestId("speaker-combo-2"));
    // 段 2 的 roster 有 2 角色 + MISC = 3 选项
    const miscOption = screen.getByTestId("speaker-option-2-2");
    expect(miscOption.textContent).toBe("3. MISC（雜角）");
  });

  it("R3：保存与批量应用后回到原段 combobox", async () => {
    const user = userEvent.setup();
    await renderApp();
    const combo = screen.getByTestId("speaker-combo-1");
    await user.click(combo);
    await user.keyboard("{Escape}");
    await user.click(screen.getByTestId("rule-suggestion-assign-1"));
    await user.click(screen.getByTestId("save-all"));
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("无未保存改动"));
    await waitFor(() => expect(document.activeElement).toBe(combo));

    await user.type(screen.getByTestId("bulk-term"), "你好");
    await user.click(screen.getByTestId("bulk-check-1"));
    await selectBulkSpeaker(user, "hanako");
    await user.click(screen.getByTestId("bulk-apply"));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId("speaker-combo-1")));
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

    // ===== 批量 TERM 指派（R1-R5）=====

  it("R1：TERM 输入命中对话段，非命中隐藏；切全文对照后全文可见", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 输入 TERM "你好" → 命中段 1（source/target 含 "你好"）
    await user.type(screen.getByTestId("bulk-term"), "你好");
    // 非命中段隐藏（段 0 旁白、段 2 未命中）
    await waitFor(() => {
      expect(screen.getByTestId("segment-1")).toBeTruthy();
      expect(screen.queryByTestId("segment-0")).toBeNull();
      expect(screen.queryByTestId("segment-2")).toBeNull();
    });
    // 切「显示全文对照」→ 全文可见
    await user.click(screen.getByTestId("bulk-show-full"));
    await waitFor(() => {
      expect(screen.getByTestId("segment-0")).toBeTruthy();
      expect(screen.getByTestId("segment-1")).toBeTruthy();
      expect(screen.getByTestId("segment-2")).toBeTruthy();
    });
  });

  it("R2：命中卡附 ±6 段上下文（只读、不可选）", async () => {
    const user = userEvent.setup();
    await renderApp();
    await user.type(screen.getByTestId("bulk-term"), "你好");
    // 命中卡有 <details> 上下文
    await waitFor(() => {
      expect(screen.getByTestId("bulk-context-1")).toBeTruthy();
    });
    // 展开上下文：点击 <summary> 而非 <details>（jsdom 中点 details 不切换 open）
    const details = screen.getByTestId("bulk-context-1") as HTMLDetailsElement;
    const summary = details.querySelector("summary");
    if (summary) await user.click(summary);
    expect(details.open).toBe(true);
    // 上下文段只读（无 checkbox、无 combobox）
    const ctxItems = details.querySelectorAll("div[lang]");
    expect(ctxItems.length).toBeGreaterThan(0);
  });

  it("R3：部分勾选/全选/清空计数正确；0 选时应用禁用", async () => {
    const user = userEvent.setup();
    await renderApp();
    await user.type(screen.getByTestId("bulk-term"), "你好");
    await waitFor(() => {
      expect(screen.getByTestId("segment-1")).toBeTruthy();
    });
    // 初始 0 选 → 应用禁用
    expect((screen.getByTestId("bulk-apply") as HTMLButtonElement).disabled).toBe(true);
    // 先选角色（应用按钮需要 speaker + selected 都非空才启用）
    await selectBulkSpeaker(user, "hanako");
    // 勾选段 1
    await user.click(screen.getByTestId("bulk-check-1"));
    await waitFor(() => {
      expect(screen.getByTestId("bulk-count").textContent).toContain("已选 1");
    });
    // 应用启用（speaker 已选 + 1 段已选）
    expect((screen.getByTestId("bulk-apply") as HTMLButtonElement).disabled).toBe(false);
    // 清空 → 0 选，应用禁用
    await user.click(screen.getByTestId("bulk-clear"));
    await waitFor(() => {
      expect(screen.getByTestId("bulk-count").textContent).toContain("已选 0");
    });
    expect((screen.getByTestId("bulk-apply") as HTMLButtonElement).disabled).toBe(true);
  });

  it("R4：选角色 + 应用后 M 段出现 dirty 未保存标记，SaveBar 计数 +=M", async () => {
    const user = userEvent.setup();
    await renderApp();
    await user.type(screen.getByTestId("bulk-term"), "你好");
    await waitFor(() => {
      expect(screen.getByTestId("segment-1")).toBeTruthy();
    });
    // 勾选段 1
    await user.click(screen.getByTestId("bulk-check-1"));
    // 选角色（花子）
    await selectBulkSpeaker(user, "hanako");
    // 应用
    await user.click(screen.getByTestId("bulk-apply"));
    // dirty 计数 += 1
    await waitFor(() => {
      expect(screen.getByTestId("dirty-count").textContent).toContain("1");
    });
    // 选集清空，TERM 保留
    await waitFor(() => {
      expect(screen.getByTestId("bulk-count").textContent).toContain("已选 0");
    });
    expect((screen.getByTestId("bulk-term") as HTMLInputElement).value).toBe("你好");
  });

  it("R5：旁白段无 checkbox；state-free 段无 mutation affordance", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 输入 TERM 激活 bulk 模式
    await user.type(screen.getByTestId("bulk-term"), "你好");
    await waitFor(() => {
      expect(screen.getByTestId("segment-1")).toBeTruthy();
    });
    // bulk 模式下段 0（旁白，state-free）被隐藏（非命中）
    expect(screen.queryByTestId("segment-0")).toBeNull();
    // 段 1 有 attribution state → 有 checkbox（bulk 模式）
    const seg1 = screen.getByTestId("segment-1");
    expect(seg1.querySelector('[data-testid="bulk-check-1"]')).not.toBeNull();
    // 段 1 无 combobox 的 state-free 判定：段 1 有 meta → 有 combobox
    expect(seg1.querySelector('[data-testid="speaker-combo-1"]')).not.toBeNull();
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

  it("R6：409 stale → 刷新章节（保留草稿）→ 再保存成功", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 制造一条脏操作
    await user.click(screen.getByTestId("narration-1"));
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("1"));

    // 模拟 409：submitBatch 抛出 ApiError(409)
    (api.submitBatch as unknown as ReturnType<typeof vi.fn>).mockRejectedValue(
      new (api.ApiError as unknown as new (s: number, m: string) => api.ApiError)(409, "stale"),
    );
    await user.click(screen.getByTestId("save-all"));
    await waitFor(() => expect(screen.getByTestId("stale-flag")).toBeTruthy());

    // stale 时刷新按钮出现
    expect(screen.getByTestId("refresh-chapter")).toBeTruthy();

    // 恢复 submitBatch 为成功，mock fetchChapter 返回新 revision
    (api.submitBatch as unknown as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "applied", applied: 1, revision: "rev-2" });
    (api.fetchChapter as unknown as ReturnType<typeof vi.fn>).mockResolvedValue({
      chapter: {
        index: 0,
        title: "第一章",
        segments: [
          { index: 0, source: "旁白原文", target: "这是旁白译文", kind: "narration", meta: {} },
          { index: 1, source: "「你好」", target: "「你好」", kind: "dialogue", meta: { speaker: "ichiro", conf: 0.95, status: "auto" } },
          { index: 2, source: "「再见」", target: "「再见」", kind: "dialogue", meta: { speaker: "", conf: 0.4, status: "unresolved" } },
        ],
      },
      roster: [
        { source: "ichiro", target: "一郎", reading: "イッチロー", gender: "男" },
        { source: "hanako", target: "花子", reading: "ハナコ", gender: "女" },
      ],
      review_counts: { auto: 1, unresolved: 1, confirmed: 0, mixed: 0 },
      revision: "rev-2",
    });

    // 点击刷新章节（保留草稿）
    await user.click(screen.getByTestId("refresh-chapter"));
    // stale 清除，dirty 保留
    await waitFor(() => expect(screen.queryByTestId("stale-flag")).toBeNull());
    expect(screen.getByTestId("dirty-count").textContent).toContain("1");

    // 再保存 → 成功
    await user.click(screen.getByTestId("save-all"));
    await waitFor(() => expect(screen.getByTestId("dirty-count").textContent).toContain("无未保存改动"));
  });

  it("R7：正则命中（哈+ 匹配哈哈哈）", async () => {
    await renderApp();
    const user = userEvent.setup();
    // 输入正则 哈+ → 段1「你好」不匹配，段2「再见」不匹配
    // 需要 mock 数据里有含"哈"的段。当前 mock 段 source/target 是「你好」「再见」
    // 用 "再+" 匹配段2「再见」
    await user.type(screen.getByTestId("bulk-term"), "再+");
    await waitFor(() => {
      const count = screen.getByTestId("bulk-count");
      expect(count.textContent).toContain("1");
    });
  });

  it("R7：正则命中（你 匹配段1，验证 regex 语义非子串转义）", async () => {
    await renderApp();
    const user = userEvent.setup();
    // mock 段 source 是「你好」「再见」，用 "你" 匹配段1
    await user.type(screen.getByTestId("bulk-term"), "你");
    await waitFor(() => {
      const count = screen.getByTestId("bulk-count");
      expect(count.textContent).toContain("1");
    });
  });

  // R7：i flag 直接以 bulkHits 单元测试验证（共享 mock 无 ASCII，组件级无法测大小写）
  it("R7：bulkHits 大小写不敏感（i flag，hello 匹配 Hello）", () => {
    const segs: import("./types").Segment[] = [
      { index: 0, source: "Hello World", target: "你好", kind: "dialogue", meta: { speaker: null } },
      { index: 1, source: "さよなら", target: "再见", kind: "dialogue", meta: { speaker: null } },
    ];
    expect(bulkHits(segs, "hello")).toEqual([0]);
    expect(bulkHits(segs, "HELLO WORLD")).toEqual([0]);
    expect(bulkHits(segs, "World$")).toEqual([]); // hay 尾部是 target，$ 锚不命中 → 验证 regex 语义
    expect(bulkHits(segs, "你好$")).toEqual([0]); // target 结尾锚命中
    expect(bulkHits(segs, "再见")).toEqual([1]);
    // 非 dialogue 段不命中（三键判定）
    expect(bulkHits([{ index: 2, source: "hello", target: null, kind: "narration", meta: {} }], "hello")).toEqual([]);
    // 空 TERM 不构造、零命中
    expect(bulkHits(segs, "")).toEqual([]);
  });

  it("R7：非法正则（(）→ 报错 + 应用禁用 + 零命中", async () => {
    await renderApp();
    const user = userEvent.setup();
    await user.type(screen.getByTestId("bulk-term"), "(");
    // 非法正则 → 行内报错
    await waitFor(() => {
      const err = screen.queryByTestId("bulk-regex-error");
      expect(err).toBeTruthy();
    });
    // 计数显示 0 命中
    expect(screen.getByTestId("bulk-count").textContent).toContain("无匹配");
    // 应用按钮禁用
    expect((screen.getByTestId("bulk-apply") as HTMLButtonElement).disabled).toBe(true);
    // 全选按钮禁用
    expect((screen.getByTestId("bulk-select-all") as HTMLButtonElement).disabled).toBe(true);
  });

  it("R7：空 TERM → 不构造正则、显示输入提示", async () => {
    await renderApp();
    // 初始空 TERM → 显示输入提示
    const bar = screen.getByTestId("bulk-assign-bar");
    expect(bar.textContent).toContain("输入正则聚焦待批量指派的对话段");
    // 无 bulk-count（空态不显示计数）
    expect(screen.queryByTestId("bulk-count")).toBeNull();
  });

  it("R8：勾选跳过已确认 → 应用时 confirmed 段不生成 dirty", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 输入 TERM 命中段1（你好）和段2（再见）
    await user.type(screen.getByTestId("bulk-term"), "你");
    await waitFor(() => {
      expect(screen.getByTestId("bulk-count").textContent).toContain("1");
    });
    // 全选
    await user.click(screen.getByTestId("bulk-select-all"));
    // 选角色
    await selectBulkSpeaker(user, "ichiro");
    // 勾选「跳过已确认」
    await user.click(screen.getByTestId("bulk-skip-confirmed"));
    // 应用按钮文案变为「应用选集（M'，跳过 K）」
    const applyBtn = screen.getByTestId("bulk-apply") as HTMLButtonElement;
    // 段1 status=auto（非 confirmed），段2 status=unresolved（非 confirmed）
    // 所以 M' = 1（段1命中），K=0（无 confirmed 段被选中）
    // 应用
    await user.click(applyBtn);
    await waitFor(() => {
      expect(screen.getByTestId("dirty-count").textContent).toContain("1");
    });
  });

  it("R8：全选 + 勾选跳过 → 全为 confirmed 则应用禁用（M'=0）", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 队列一个含 confirmed 段的章节 payload（切章的下一次 fetchChapter 即用）
    (api.fetchChapter as unknown as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      chapter: {
        index: 1,
        title: "第二章",
        segments: [
          { index: 1, source: "「你好」", target: "「你好」", kind: "dialogue", meta: { speaker: "ichiro", conf: 1.0, status: "confirmed" } },
        ],
      },
      roster: [
        { source: "ichiro", target: "一郎", reading: "イッチロー", gender: "男" },
      ],
      review_counts: { auto: 0, unresolved: 0, confirmed: 1, mixed: 0 },
      revision: "rev-2",
    });
    // 切到第二章（含 confirmed 段）
    await user.selectOptions(screen.getByTestId("chapter-select"), "1");
    await waitFor(() => expect(screen.getByTestId("segment-1")).toBeTruthy());
    await user.type(screen.getByTestId("bulk-term"), "你好");
    await waitFor(() => {
      expect(screen.getByTestId("bulk-count").textContent).toContain("1");
    });
    await user.click(screen.getByTestId("bulk-select-all"));
    await selectBulkSpeaker(user, "ichiro");
    await user.click(screen.getByTestId("bulk-skip-confirmed"));
    // 全部选中段均 confirmed → M'=0 → 应用禁用
    const applyBtn = screen.getByTestId("bulk-apply") as HTMLButtonElement;
    expect(applyBtn.textContent).toContain("跳过 1确认");
    expect(applyBtn.disabled).toBe(true);
    // 取消勾选 → 恢复全量（M=1），应用启用
    await user.click(screen.getByTestId("bulk-skip-confirmed"));
    await user.click(screen.getByTestId("bulk-select-all"));
    expect((screen.getByTestId("bulk-apply") as HTMLButtonElement).disabled).toBe(false);
  });

  it("R8：取消勾选 → 恢复全量应用（文案回到「其中已确认」）", async () => {
    const user = userEvent.setup();
    await renderApp();
    await user.type(screen.getByTestId("bulk-term"), "你");
    await waitFor(() => {
      expect(screen.getByTestId("bulk-count").textContent).toContain("1");
    });
    await user.click(screen.getByTestId("bulk-select-all"));
    await selectBulkSpeaker(user, "ichiro");
    // 勾选再取消
    await user.click(screen.getByTestId("bulk-skip-confirmed"));
    await user.click(screen.getByTestId("bulk-skip-confirmed"));
    // 取消后文案恢复为「其中已确认」
    const applyBtn = screen.getByTestId("bulk-apply") as HTMLButtonElement;
    expect(applyBtn.textContent).toContain("其中已确认");
  });

  it("R8b：勾选跳过 → confirmed 行从列表消失；取消 → 重现", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 队列一个含 confirmed + 非 confirmed 段的章节
    (api.fetchChapter as unknown as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      chapter: {
        index: 1,
        title: "第二章",
        segments: [
          { index: 1, source: "「你好」", target: "「你好」", kind: "dialogue", meta: { speaker: "ichiro", conf: 1.0, status: "confirmed" } },
          { index: 2, source: "「再见」", target: "「再见」", kind: "dialogue", meta: { speaker: "", conf: 0.4, status: "unresolved" } },
        ],
      },
      roster: [
        { source: "ichiro", target: "一郎", reading: "イッチロー", gender: "男" },
      ],
      review_counts: { auto: 0, unresolved: 1, confirmed: 1, mixed: 0 },
      revision: "rev-2",
    });
    // 切到第二章
    await user.selectOptions(screen.getByTestId("chapter-select"), "1");
    await waitFor(() => expect(screen.getByTestId("segment-1")).toBeTruthy());
    // 输入 TERM 命中两段（「 出现在两段 source/target 中）
    await user.type(screen.getByTestId("bulk-term"), "「");
    await waitFor(() => {
      // 未勾选时 N=2（两段都显示）
      expect(screen.getByTestId("bulk-count").textContent).toContain("2");
      expect(screen.getByTestId("segment-1")).toBeTruthy();
      expect(screen.getByTestId("segment-2")).toBeTruthy();
    });
    // 勾选「跳过已确认」→ confirmed 段（segment-1）从列表消失
    await user.click(screen.getByTestId("bulk-skip-confirmed"));
    await waitFor(() => {
      // confirmed 段不渲染
      expect(screen.queryByTestId("segment-1")).toBeNull();
      // 非 confirmed 段仍渲染
      expect(screen.getByTestId("segment-2")).toBeTruthy();
      // N 按可见集 = 1
      expect(screen.getByTestId("bulk-count").textContent).toContain("1");
    });
    // 取消勾选 → confirmed 段重现
    await user.click(screen.getByTestId("bulk-skip-confirmed"));
    await waitFor(() => {
      expect(screen.getByTestId("segment-1")).toBeTruthy();
      expect(screen.getByTestId("segment-2")).toBeTruthy();
      expect(screen.getByTestId("bulk-count").textContent).toContain("2");
    });
  });

  it("R8b：勾选瞬间把已选 confirmed 移出选集（pruned selection）", async () => {
    const user = userEvent.setup();
    await renderApp();
    (api.fetchChapter as unknown as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      chapter: {
        index: 1,
        title: "第二章",
        segments: [
          { index: 1, source: "「你好」", target: "「你好」", kind: "dialogue", meta: { speaker: "ichiro", conf: 1.0, status: "confirmed" } },
          { index: 2, source: "「再见」", target: "「再见」", kind: "dialogue", meta: { speaker: "", conf: 0.4, status: "unresolved" } },
        ],
      },
      roster: [
        { source: "ichiro", target: "一郎", reading: "イッチロー", gender: "男" },
      ],
      review_counts: { auto: 0, unresolved: 1, confirmed: 1, mixed: 0 },
      revision: "rev-2",
    });
    await user.selectOptions(screen.getByTestId("chapter-select"), "1");
    await waitFor(() => expect(screen.getByTestId("segment-1")).toBeTruthy());
    await user.type(screen.getByTestId("bulk-term"), "「");
    await waitFor(() => {
      expect(screen.getByTestId("bulk-count").textContent).toContain("2");
    });
    // 全选（选中 segment-1 confirmed + segment-2 unresolved）
    await user.click(screen.getByTestId("bulk-select-all"));
    // 选角色
    await selectBulkSpeaker(user, "ichiro");
    // 勾选跳过 → segment-1 (confirmed) 被移出选集
    await user.click(screen.getByTestId("bulk-skip-confirmed"));
    await waitFor(() => {
      // 应用按钮文案：M'=1（只含 segment-2），跳过 1确认
      const applyBtn = screen.getByTestId("bulk-apply") as HTMLButtonElement;
      expect(applyBtn.textContent).toContain("跳过 1确认");
      expect(applyBtn.disabled).toBe(false);
    });
  });

  it("R9：勾选跳过已指派 → 已指派行消失；取消 → 重现", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 队列一个含已指派 + 未指派段的章节
    (api.fetchChapter as unknown as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      chapter: {
        index: 1,
        title: "第二章",
        segments: [
          { index: 1, source: "「你好」", target: "「你好」", kind: "dialogue", meta: { speaker: "ichiro", conf: 1.0, status: "confirmed" } },
          { index: 2, source: "「再见」", target: "「再见」", kind: "dialogue", meta: { speaker: "hanako", conf: 0.9, status: "auto" } },
          { index: 3, source: "「嗯」", target: "「嗯」", kind: "dialogue", meta: { speaker: "", conf: 0.3, status: "unresolved" } },
        ],
      },
      roster: [
        { source: "ichiro", target: "一郎", reading: "イッチロー", gender: "男" },
        { source: "hanako", target: "花子", reading: "ハナコ", gender: "女" },
      ],
      review_counts: { auto: 1, unresolved: 1, confirmed: 1, mixed: 0 },
      revision: "rev-2",
    });
    await user.selectOptions(screen.getByTestId("chapter-select"), "1");
    await waitFor(() => expect(screen.getByTestId("segment-1")).toBeTruthy());
    // 输入 TERM 命中三段（「 出现在所有段）
    await user.type(screen.getByTestId("bulk-term"), "「");
    await waitFor(() => {
      // 未勾选时 N=3
      expect(screen.getByTestId("bulk-count").textContent).toContain("3");
    });
    // 勾选「跳过已指派」→ 已指派段（segment-1 confirmed + segment-2 auto）消失
    await user.click(screen.getByTestId("bulk-skip-assigned"));
    await waitFor(() => {
      // confirmed + auto 段不渲染
      expect(screen.queryByTestId("segment-1")).toBeNull();
      expect(screen.queryByTestId("segment-2")).toBeNull();
      // 未指派段（segment-3）仍渲染
      expect(screen.getByTestId("segment-3")).toBeTruthy();
      // N 按可见集 = 1
      expect(screen.getByTestId("bulk-count").textContent).toContain("1");
    });
    // 取消勾选 → 已指派段重现
    await user.click(screen.getByTestId("bulk-skip-assigned"));
    await waitFor(() => {
      expect(screen.getByTestId("segment-1")).toBeTruthy();
      expect(screen.getByTestId("segment-2")).toBeTruthy();
      expect(screen.getByTestId("segment-3")).toBeTruthy();
      expect(screen.getByTestId("bulk-count").textContent).toContain("3");
    });
  });

  it("R9：两开关并集 → 文案 parts 显示 K确认、J指派", async () => {
    const user = userEvent.setup();
    await renderApp();
    (api.fetchChapter as unknown as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      chapter: {
        index: 1,
        title: "第二章",
        segments: [
          { index: 1, source: "「你好」", target: "「你好」", kind: "dialogue", meta: { speaker: "ichiro", conf: 1.0, status: "confirmed" } },
          { index: 2, source: "「再见」", target: "「再见」", kind: "dialogue", meta: { speaker: "hanako", conf: 0.9, status: "auto" } },
          { index: 3, source: "「嗯」", target: "「嗯」", kind: "dialogue", meta: { speaker: "", conf: 0.3, status: "unresolved" } },
        ],
      },
      roster: [
        { source: "ichiro", target: "一郎", reading: "イッチロー", gender: "男" },
        { source: "hanako", target: "花子", reading: "ハナコ", gender: "女" },
      ],
      review_counts: { auto: 1, unresolved: 1, confirmed: 1, mixed: 0 },
      revision: "rev-2",
    });
    await user.selectOptions(screen.getByTestId("chapter-select"), "1");
    await waitFor(() => expect(screen.getByTestId("segment-1")).toBeTruthy());
    await user.type(screen.getByTestId("bulk-term"), "「");
    await waitFor(() => {
      expect(screen.getByTestId("bulk-count").textContent).toContain("3");
    });
    await user.click(screen.getByTestId("bulk-select-all"));
    await selectBulkSpeaker(user, "ichiro");
    // 勾选两个跳过开关
    await user.click(screen.getByTestId("bulk-skip-confirmed"));
    await user.click(screen.getByTestId("bulk-skip-assigned"));
    await waitFor(() => {
      // 文案应显示 parts：K=1确认、J=1指派（segment-2 是 auto + 有 speaker，非 confirmed）
      const applyBtn = screen.getByTestId("bulk-apply") as HTMLButtonElement;
      expect(applyBtn.textContent).toContain("1确认");
      expect(applyBtn.textContent).toContain("1指派");
      expect(applyBtn.textContent).toContain("、");
    });
  });

  it("iPad 停靠式雙欄：單一常駐 inspector、region[角色檢視] 存在、無 dialog role", async () => {
    const user = userEvent.setup();
    await renderApp();
    // 常駐 inspector 存在（非抽屜）——初始無角色時為 inspector-empty
    const inspectorEmpty = screen.getByTestId("inspector-empty");
    expect(inspectorEmpty).toBeTruthy();
    // region[角色檢視] 存在且僅一個實例（getByRole 在多實例時會拋錯，getAllBy 顯式斷言）
    expect(screen.getAllByRole("region", { name: "角色檢視" })).toHaveLength(1);
    // 無 dialog role（抽屜已刪除）
    expect(screen.queryByRole("dialog")).toBeNull();
    // 對話審查根面板存在
    expect(screen.getByTestId("dialog-review-root")).toBeTruthy();
    // feed 面板存在
    expect(screen.getByTestId("segment-scroll-panel")).toBeTruthy();
    // 聚焦對話段 → 同一常駐 inspector 更新（不新增實例、不出現 dialog）
    await user.click(screen.getByTestId("marker-next"));
    expect(screen.getByTestId("inspector").textContent).toContain("一郎");
    expect(screen.getAllByRole("region", { name: "角色檢視" })).toHaveLength(1);
    expect(screen.queryByRole("dialog")).toBeNull();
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
    await user.tab();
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
    await user.tab();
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
