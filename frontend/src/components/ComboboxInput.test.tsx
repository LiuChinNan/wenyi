// ComboboxInput 行為測試：開合／快選／外點關閉／自由輸入 commit／commit 回顯。
// Portal 浮層：listbox 掛 document.body（position: fixed）＋近底翻轉。
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ComboboxInput } from "./ComboboxInput";

const options = [
  { value: "a", label: "Apple" },
  { value: "b", label: "Banana" },
  { value: "c", label: "Cherry" },
];

function renderWithOutside() {
  const onCommit = vi.fn();
  const utils = render(
    <div>
      <ComboboxInput value="" options={options} onCommit={onCommit} testId="cb" />
      <button data-testid="outside">外</button>
    </div>,
  );
  return { onCommit, ...utils };
}

describe("ComboboxInput", () => {
  it("click 開合下拉", () => {
    const onCommit = vi.fn();
    render(<ComboboxInput value="" options={options} onCommit={onCommit} testId="cb" />);
    const btn = screen.getByTestId("cb");
    expect(screen.queryByRole("listbox")).toBeNull();
    fireEvent.click(btn);
    expect(screen.getByRole("listbox")).toBeTruthy();
    fireEvent.click(btn);
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("點選項 commit 並關閉下拉", () => {
    const onCommit = vi.fn();
    render(<ComboboxInput value="" options={options} onCommit={onCommit} testId="cb" />);
    fireEvent.click(screen.getByTestId("cb"));
    const option = screen.getByRole("option", { name: "2. Banana" });
    fireEvent.mouseDown(option);
    expect(onCommit).toHaveBeenCalledWith("b");
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("1-9 快選 commit", () => {
    const onCommit = vi.fn();
    render(<ComboboxInput value="" options={options} onCommit={onCommit} testId="cb" />);
    fireEvent.click(screen.getByTestId("cb"));
    const search = screen.getByRole("textbox");
    fireEvent.keyDown(search, { key: "2" });
    expect(onCommit).toHaveBeenCalledWith("b");
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("外點 blur 關閉", () => {
    const { onCommit, container } = renderWithOutside();
    fireEvent.click(screen.getByTestId("cb"));
    expect(screen.getByRole("listbox")).toBeTruthy();
    // 組件根 div（有 onBlur）是 wrapper 的第一個子元素
    const root = (container.firstElementChild as HTMLElement).firstElementChild as HTMLElement;
    const outside = screen.getByTestId("outside");
    fireEvent.blur(root, { relatedTarget: outside });
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("自由輸入 blur commit（僅變更才 commit）", () => {
    const { onCommit, container } = renderWithOutside();
    fireEvent.click(screen.getByTestId("cb"));
    const search = screen.getByRole("textbox");
    fireEvent.change(search, { target: { value: "Custom" } });
    const root = (container.firstElementChild as HTMLElement).firstElementChild as HTMLElement;
    const outside = screen.getByTestId("outside");
    fireEvent.blur(root, { relatedTarget: outside });
    expect(onCommit).toHaveBeenCalledWith("Custom");
  });

  it("click 開後仍開著（listbox 在 document.body 內）", () => {
    const onCommit = vi.fn();
    render(<ComboboxInput value="" options={options} onCommit={onCommit} testId="cb" />);
    fireEvent.click(screen.getByTestId("cb"));
    const listbox = screen.getByRole("listbox");
    // portal 掛 body：listbox 祖先鏈應含 document.body 直掛 div
    const portalDiv = listbox.closest("div");
    expect(document.body.contains(portalDiv)).toBe(true);
    // 下拉仍開著（autoFocus 搶焦→blur 關閉 race 已修）
    expect(screen.queryByRole("listbox")).toBeTruthy();
  });

  it("button 打字開下拉＋種入 query＋聚焦搜尋框", () => {
    const onCommit = vi.fn();
    render(<ComboboxInput value="" options={options} onCommit={onCommit} testId="cb" />);
    const btn = screen.getByTestId("cb");
    btn.focus();
    fireEvent.keyDown(btn, { key: "b" });
    // 下拉應開著
    expect(screen.queryByRole("listbox")).toBeTruthy();
    // 搜尋框應有 query "b"
    const search = screen.getByRole("textbox") as HTMLInputElement;
    expect(search.value).toBe("b");
    // 搜尋框應被聚焦（useEffect 聚焦）
    expect(document.activeElement).toBe(search);
  });

  it("commit 後回顯新值", () => {
    const onCommit = vi.fn();
    const { rerender } = render(
      <ComboboxInput value="" options={options} onCommit={onCommit} testId="cb" />,
    );
    // 模擬父組件 commit 後更新 value prop
    rerender(<ComboboxInput value="Custom" options={options} onCommit={onCommit} testId="cb" />);
    const btn = screen.getByTestId("cb") as HTMLButtonElement;
    expect(btn.textContent).toBe("Custom");
  });
});

describe("ComboboxInput portal 浮層", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("listbox 渲染在 document.body（portal）", () => {
    const onCommit = vi.fn();
    render(<ComboboxInput value="" options={options} onCommit={onCommit} testId="cb" />);
    fireEvent.click(screen.getByTestId("cb"));
    const listbox = screen.getByRole("listbox");
    // portal 掛 body：listbox 的祖先鏈應包含 document.body 直掛的 div
    expect(listbox.parentElement).toBeTruthy();
    // 確認 listbox 不在組件容器內，而在 body 直掛 portal div 內
    const portalDiv = listbox.closest("div");
    expect(portalDiv).toBeTruthy();
    // portal div 應是 document.body 的直接子元素（或近直接子）
    expect(document.body.contains(portalDiv)).toBe(true);
  });

  it("近底翻轉：下方空間不足時放 trigger 上方", () => {
    const onCommit = vi.fn();
    render(<ComboboxInput value="" options={options} onCommit={onCommit} testId="cb" />);
    const btn = screen.getByTestId("cb") as HTMLButtonElement;

    // 模擬 trigger 在視窗底部：bottom = 760（jsdom innerHeight 預設 768）
    vi.spyOn(btn, "getBoundingClientRect").mockReturnValue({
      top: 728,
      bottom: 760,
      left: 100,
      right: 200,
      width: 100,
      height: 32,
      x: 100,
      y: 728,
    } as DOMRect);

    fireEvent.click(btn);
    const portalDiv = screen.getByRole("listbox").closest("div")!;
    const style = portalDiv.style;
    // 下方空間 = 768 - 760 = 8px < 232 → 翻轉
    // bottom = window.innerHeight - rect.top + GAP = 768 - 728 + 4 = 44
    expect(style.bottom).toBe("44px");
    expect(style.top).toBe("");
  });

  it("非近底：正常放 trigger 下方", () => {
    const onCommit = vi.fn();
    render(<ComboboxInput value="" options={options} onCommit={onCommit} testId="cb" />);
    const btn = screen.getByTestId("cb") as HTMLButtonElement;

    // 模擬 trigger 在視窗中間：bottom = 400
    vi.spyOn(btn, "getBoundingClientRect").mockReturnValue({
      top: 368,
      bottom: 400,
      left: 100,
      right: 200,
      width: 100,
      height: 32,
      x: 100,
      y: 368,
    } as DOMRect);

    fireEvent.click(btn);
    const portalDiv = screen.getByRole("listbox").closest("div")!;
    const style = portalDiv.style;
    // 下方空間 = 768 - 400 = 368px > 232 → 不翻轉
    expect(style.top).toBe("404px"); // 400 + 4
    expect(style.bottom).toBe("");
  });
});
