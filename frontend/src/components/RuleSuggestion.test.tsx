// 規則建議卡：歧義與無證據只可閱讀，不能偽裝成可套用答案。
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { RuleSuggestion } from "./RuleSuggestion";

const roster = [
  { source: "ichiro", target: "一郎" },
  { source: "hanako", target: "花子" },
];

describe("RuleSuggestion", () => {
  it("weak 以灰階虛線與僅供參考標記呈現，仍交給既有 assign", () => {
    const onAssign = vi.fn();
    render(
      <RuleSuggestion
        suggestion={{ chapter: 0, segment: 1, speaker: "hanako", status: "weak", matched_cues: ["です"], anchors: ["ch2:181"], colliding: [] }}
        roster={roster}
        onAssign={onAssign}
      />,
    );

    const card = screen.getByTestId("rule-suggestion-1");
    expect(card.dataset.status).toBe("weak");
    expect(card.className).toContain("border-dashed");
    expect(card.textContent).toContain("僅供參考");
    screen.getByTestId("rule-suggestion-assign-1").click();
    expect(onAssign).toHaveBeenCalledWith("hanako");
  });

  it("ambiguous 與 none 顯示不同的人工審查狀態，沒有 assign 控制", () => {
    const onAssign = vi.fn();
    const { rerender } = render(
      <RuleSuggestion
        suggestion={{ chapter: 0, segment: 2, speaker: null, status: "ambiguous", matched_cues: ["だろ"], anchors: ["ch2:181"], colliding: ["ichiro", "hanako"] }}
        roster={roster}
        onAssign={onAssign}
      />,
    );
    expect(screen.getByTestId("rule-suggestion-2").textContent).toContain("有歧義");
    expect(screen.queryByTestId("rule-suggestion-assign-2")).toBeNull();

    rerender(
      <RuleSuggestion
        suggestion={{ chapter: 0, segment: 2, speaker: null, status: "none", matched_cues: [], anchors: [], colliding: [] }}
        roster={roster}
        onAssign={onAssign}
      />,
    );
    expect(screen.getByTestId("rule-suggestion-2").textContent).toContain("無建議");
    expect(screen.getByTestId("rule-suggestion-2").textContent).toContain("未找到足夠證據");
    expect(onAssign).not.toHaveBeenCalled();
  });
});
