// 術語 subtype／extra 雙 combobox：靜態 v1 預定義＋動態 DISTINCT＋自由輸入。
// 依 primary type 過濾下拉選項；自由輸入放行（blur 時 commit）。
import { useEffect, useRef, useState } from "react";

interface ComboboxOption {
  value: string;
  label: string;
}

interface Props {
  value: string;
  options: ComboboxOption[];
  onCommit: (value: string) => void;
  testId: string;
  placeholder?: string;
  ariaLabel?: string;
}

const inputCls = "w-full min-w-[8rem] rounded border border-ink/20 bg-white px-2 py-1 text-sm";

export function ComboboxInput({ value, options, onCommit, testId, placeholder, ariaLabel }: Props) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  // 過濾選項（依 query）
  const filtered = query
    ? options.filter((o) => o.label.toLowerCase().includes(query.toLowerCase()) || o.value.toLowerCase().includes(query.toLowerCase()))
    : options;

  // 打開時定位到當前值
  useEffect(() => {
    if (!open) return;
    const idx = options.findIndex((o) => o.value === value);
    setActive(idx >= 0 ? idx : 0);
  }, [open, value, options]);

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((a) => Math.min(a + 1, filtered.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => Math.max(a - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (filtered[active]) {
        onCommit(filtered[active].value);
        setOpen(false);
        setQuery("");
      }
    } else if (e.key === "Escape") {
      e.preventDefault();
      setOpen(false);
      setQuery("");
    }
  }

  function handleBlur() {
    // 自由輸入：blur 時 commit 當前輸入值
    const current = inputRef.current?.value ?? value;
    if (current !== value) onCommit(current);
    setOpen(false);
    setQuery("");
  }

  return (
    <div className="relative" onKeyDown={handleKeyDown}>
      <input
        ref={inputRef}
        className={inputCls}
        defaultValue={value}
        placeholder={placeholder}
        aria-label={ariaLabel}
        data-testid={testId}
        onFocus={() => setOpen(true)}
        onBlur={handleBlur}
      />
      {open && (
        <div className="absolute z-10 mt-1 w-full">
          <input
            aria-label="搜索"
            className="mb-1 w-full rounded border border-ink/20 px-2 py-1 text-sm"
            placeholder="搜索…"
            value={query}
            autoFocus
            tabIndex={-1}
            onChange={(e) => {
              setQuery(e.target.value);
              setActive(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && filtered[active]) {
                e.stopPropagation();
                onCommit(filtered[active].value);
                setOpen(false);
                setQuery("");
              }
            }}
          />
          <ul
            role="listbox"
            className="max-h-48 overflow-auto rounded border border-ink/20 bg-white py-1"
          >
            {filtered.map((o, i) => (
              <li
                key={o.value}
                role="option"
                aria-selected={i === active}
                tabIndex={-1}
                className={`cursor-pointer px-3 py-1 text-sm ${i === active ? "bg-accent-soft" : ""}`}
                onMouseDown={(e) => {
                  e.preventDefault();
                  onCommit(o.value);
                  setOpen(false);
                  setQuery("");
                }}
              >
                {o.label}
              </li>
            ))}
            {filtered.length === 0 && <li className="px-3 py-1 text-sm text-ink/50">無匹配選項</li>}
          </ul>
        </div>
      )}
    </div>
  );
}
