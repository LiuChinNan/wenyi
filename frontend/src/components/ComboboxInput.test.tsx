// ComboboxInput 行為測試：開合／快選／外點關閉／自由輸入 commit／commit 回顯。
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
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
