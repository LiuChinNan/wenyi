// 角色侧栏三段展示（Dialog keys / Global info / Chapter info）与空态测试。
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { CharacterInspector } from "./components/CharacterInspector";
import type { Character } from "./types";

const globalChar: Character = {
  source: "波多江秀一",
  target: "波多江",
  reading: "ハタエ",
  gender: "男",
  aliases: ["波多江くん", "波多江"],
  note: "全局备注",
  human: "主角",
  age: "28",
  manual: true,
  sexual_excitation_cues: "视觉刺激",
  sexual_inhibition_cues: "羞怯",
  sexual_desire_and_arousal: "中等",
  illustrate_reference: "见第3章插图",
};

const chapterChar: Character = {
  source: "波多江くん",
  target: "波多江",
  reading: "ハタエ",
  gender: "男",
  note: "本章欲求不满",
  sexual_excitation_cues: "视觉",
  sexual_inhibition_cues: "羞怯",
  sexual_desire_and_arousal: "中等",
  illustrate_reference: "见第3章插图",
  pragmatics: {
    tenor: "平辈亲近",
    deixis: "自称「俺」，称与野为「与野さん」",
    stance: "直率",
    act: "低缓和",
    modality: "欲望高",
    register: "口语短句",
    target_voice: "自然口语",
  },
};

const chapterStyle: Record<string, string> = {
  tone: "冷",
  narration: "第一人称",
  pacing: "慢",
  register: "口语",
  dialogue_style: "吐槽",
  rhetoric: "反讽",
  style_note: "克制",
};

describe("CharacterInspector 三段展示", () => {
  it("三段标题共存且互不合并", () => {
    render(
      <CharacterInspector
        character={globalChar}
        chapterChar={chapterChar}
        chapterStyle={chapterStyle}
        preview={false}
      />,
    );
    // 三段 testid 同时存在
    expect(screen.getByTestId("inspector-dialog-keys")).toBeTruthy();
    expect(screen.getByTestId("inspector-global-info")).toBeTruthy();
    expect(screen.getByTestId("inspector-chapter-info")).toBeTruthy();
    // Dialog keys：pragmatics 7 栏默认展开
    const dialog = screen.getByTestId("inspector-dialog-keys");
    expect(dialog.textContent).toContain("tenor");
    expect(dialog.textContent).toContain("deixis");
    expect(dialog.textContent).toContain("target_voice");
    // 章风格 tone/dialogue_style 以独立行展示（dt/dd 分行，不拼接）
    // tone 在 Dialog keys 和 Chapter info 各出现一次 → getAllByText 长度 2
    expect(screen.getAllByText("tone")).toHaveLength(2);
    expect(screen.getAllByText("冷")).toHaveLength(2);
    expect(screen.getAllByText("dialogue_style")).toHaveLength(2);
    expect(screen.getAllByText("吐槽")).toHaveLength(2);
    // Global info：全量记录（缺键不占位）
    const globalInfo = screen.getByTestId("inspector-global-info");
    expect(globalInfo.textContent).toContain("note");
    expect(globalInfo.textContent).toContain("human");
    // Chapter info：快照整条 + 章风格 7 键
    const chapterInfo = screen.getByTestId("inspector-chapter-info");
    expect(chapterInfo.textContent).toContain("note");
    expect(chapterInfo.textContent).toContain("tone");
  });

  it("跨章：Chapter 段随章变化，Global 段不变", () => {
    // 同一 global 角色，两章不同快照/风格
    const chapterCharCh1: Character = {
      source: "波多江くん",
      target: "波多江",
      gender: "男",
      note: "第一章：欲求不满",
      pragmatics: { target_voice: "自然口语" },
    };
    const chapterCharCh2: Character = {
      source: "波多江くん",
      target: "波多江",
      gender: "男",
      note: "第二章：情绪缓和",
      pragmatics: { target_voice: "自然口语" },
    };
    const styleCh1 = { tone: "冷", dialogue_style: "吐槽" };
    const styleCh2 = { tone: "暖", dialogue_style: "温和" };

    const { unmount } = render(
      <CharacterInspector
        character={globalChar}
        chapterChar={chapterCharCh1}
        chapterStyle={styleCh1}
        preview={false}
      />,
    );
    const globalCh1 = screen.getByTestId("inspector-global-info").textContent;
    const chapterCh1 = screen.getByTestId("inspector-chapter-info").textContent;
    unmount();

    render(
      <CharacterInspector
        character={globalChar}
        chapterChar={chapterCharCh2}
        chapterStyle={styleCh2}
        preview={false}
      />,
    );
    const globalCh2 = screen.getByTestId("inspector-global-info").textContent;
    const chapterCh2 = screen.getByTestId("inspector-chapter-info").textContent;

    // Global 段跨章不变
    expect(globalCh2).toBe(globalCh1);
    // Chapter 段随章变化
    expect(chapterCh2).not.toBe(chapterCh1);
  });

  it("无角色分析章：Chapter 段空态", () => {
    render(
      <CharacterInspector
        character={globalChar}
        chapterChar={null}
        chapterStyle={{}}
        preview={false}
      />,
    );
    expect(screen.getByTestId("inspector-chapter-info").textContent).toContain("本章无角色分析");
  });

  it("pragmatics=null：Dialog 段空态", () => {
    const legacyChapterChar: Character = {
      source: "波多江くん",
      target: "波多江",
      gender: "男",
      note: "旧角色",
      pragmatics: null,
    };
    render(
      <CharacterInspector
        character={globalChar}
        chapterChar={legacyChapterChar}
        chapterStyle={chapterStyle}
        preview={false}
      />,
    );
    expect(screen.getByTestId("inspector-dialog-keys").textContent).toContain("本章无语用档案");
  });

  it("无角色（character=null）：整栏空态", () => {
    render(
      <CharacterInspector character={null} chapterChar={null} chapterStyle={{}} preview={false} />,
    );
    expect(screen.getByTestId("inspector-empty")).toBeTruthy();
  });

  it("章风格键以独立行展示（dt/dd 分行，不拼接）", () => {
    render(
      <CharacterInspector
        character={globalChar}
        chapterChar={chapterChar}
        chapterStyle={chapterStyle}
        preview={false}
      />,
    );
    // Dialog keys 段：tone 标签与值在独立元素中
    const dialog = screen.getByTestId("inspector-dialog-keys");
    const dtTone = dialog.querySelector("dt");
    expect(dtTone).toBeTruthy();
    // 验证 tone 标签与值不在同一文本节点
    const allText = dialog.textContent ?? "";
    // 不再出现 "tone：冷" 这种拼接形式
    expect(allText).not.toContain("tone：冷");
    expect(allText).not.toContain("dialogue_style：吐槽");
    // 标签和值分别作为独立文本节点存在（tone/冷 在 Dialog keys 和 Chapter info 各一次）
    expect(screen.getAllByText("tone")).toHaveLength(2);
    expect(screen.getAllByText("冷")).toHaveLength(2);
    expect(screen.getAllByText("dialogue_style")).toHaveLength(2);
    expect(screen.getAllByText("吐槽")).toHaveLength(2);
    // Chapter info 段：7 个风格键各自独立成行
    const chapterInfo = screen.getByTestId("inspector-chapter-info");
    const chapterText = chapterInfo.textContent ?? "";
    for (const k of ["tone", "narration", "pacing", "register", "dialogue_style", "rhetoric", "style_note"]) {
      expect(chapterText).not.toContain(`${k}：`);
    }
    // 每个键的标签独立存在（narration/rhetoric 只在 Chapter info 出现一次）
    expect(screen.getByText("narration")).toBeTruthy();
    expect(screen.getByText("第一人称")).toBeTruthy();
    expect(screen.getByText("rhetoric")).toBeTruthy();
    expect(screen.getByText("反讽")).toBeTruthy();
  });

  it("Global/Chapter 段不展示 sexual_* 与 illustrate_reference 键", () => {
    render(
      <CharacterInspector
        character={globalChar}
        chapterChar={chapterChar}
        chapterStyle={chapterStyle}
        preview={false}
      />,
    );
    const globalInfo = screen.getByTestId("inspector-global-info");
    const chapterInfo = screen.getByTestId("inspector-chapter-info");
    // sexual_* 前缀键与 illustrate_reference 不出现在 Global 段
    expect(globalInfo.textContent).not.toContain("sexual_excitation_cues");
    expect(globalInfo.textContent).not.toContain("sexual_inhibition_cues");
    expect(globalInfo.textContent).not.toContain("sexual_desire_and_arousal");
    expect(globalInfo.textContent).not.toContain("illustrate_reference");
    // Chapter 段同样不展示（chapterChar 无这些键，但 filter 逻辑一致）
    expect(chapterInfo.textContent).not.toContain("sexual_excitation_cues");
    expect(chapterInfo.textContent).not.toContain("illustrate_reference");
  });
});
