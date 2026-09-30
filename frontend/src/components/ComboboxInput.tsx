// 術語 subtype／extra 雙 combobox：靜態 v1 預定義＋動態 DISTINCT＋自由輸入。
// 依 primary type 過濾下拉選項；自由輸入放行（blur 時 commit）。
// 互動核心向 SpeakerCombobox showcase 收斂：button 觸發器＋受控 search＋1-9 快選＋外點必關。
// 下拉浮層經 createPortal 掛 document.body（position: fixed），不被 sticky 面板／overflow 容器裁切。
import { createPortal } from "react-dom";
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

const triggerCls = "min-w-[8rem] rounded border border-ink/20 bg-white px-2 py-1 text-sm";
const LISTBOX_EST_HEIGHT = 228; // search input + list max-h-48 估算
const GAP = 4;

export function ComboboxInput({ value, options, onCommit, testId, placeholder, ariaLabel }: Props) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const [portalStyle, setPortalStyle] = useState<React.CSSProperties>({});
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const portalRef = useRef<HTMLDivElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const shouldFocusSearch = useRef(false);

  // 鍵盤搜尋入口：button 打字開下拉後，portal 渲染完再聚焦搜尋框
  useEffect(() => {
    if (open && shouldFocusSearch.current) {
      searchInputRef.current?.focus();
      shouldFocusSearch.current = false;
    }
  }, [open]);

  // 過濾選項（依 query）
  const filtered = query
    ? options.filter((o) => o.label.toLowerCase().includes(query.toLowerCase()) || o.value.toLowerCase().includes(query.toLowerCase()))
    : options;

  // 觸發器顯示：命中選項顯 label；自由輸入顯原始 value（永不清空）
  const current = options.find((o) => o.value === value);
  const display = current ? current.label : value || placeholder || "";

  function computePortalStyle(): React.CSSProperties {
    const rect = triggerRef.current!.getBoundingClientRect();
    const spaceBelow = window.innerHeight - rect.bottom;
    const flipUp = spaceBelow < LISTBOX_EST_HEIGHT + GAP;
    const style: React.CSSProperties = {
      position: "fixed",
      left: rect.left,
      width: rect.width,
    };
    if (flipUp) {
      style.bottom = window.innerHeight - rect.top + GAP;
    } else {
      style.top = rect.bottom + GAP;
    }
    return style;
  }

  function handleTriggerClick() {
    const nextOpen = !open;
    setOpen(nextOpen);
    setQuery("");
    if (nextOpen && triggerRef.current) {
      setPortalStyle(computePortalStyle());
    }
  }

  // 鍵盤搜尋入口：button focused 時打可列印字元 → 開下拉＋種入 query＋聚焦搜尋框
  function handleTriggerKeyDown(e: React.KeyboardEvent) {
    if (!open && e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      setOpen(true);
      setQuery(e.key);
      setActive(0);
      shouldFocusSearch.current = true;
    }
  }

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((a) => Math.min(a + 1, filtered.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => Math.max(a - 1, 0));
    } else if (open && /^[1-9]$/.test(e.key)) {
      // 1-9 快選（showcase 74-98）
      const option = filtered[Number(e.key) - 1];
      if (option) {
        e.preventDefault();
        onCommit(option.value);
        setOpen(false);
        setQuery("");
      }
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (filtered[active]) {
        onCommit(filtered[active].value);
        setOpen(false);
        setQuery("");
      } else if (query && query !== value) {
        // 自由輸入：無匹配時 commit 輸入文字（僅變更才 commit）
        onCommit(query);
        setOpen(false);
        setQuery("");
      }
    } else if (e.key === "Escape") {
      e.preventDefault();
      setOpen(false);
      setQuery("");
    }
  }

  function handleBlur(e: React.FocusEvent) {
    // 外點必關：容器級 blur，relatedTarget 仍在容器或 portal 內則不關
    const related = e.relatedTarget as Node | null;
    if (related && (containerRef.current?.contains(related) || portalRef.current?.contains(related))) return;
    if (open) {
      // 自由輸入：無匹配時外點 blur commit 輸入文字（僅變更才 commit）
      if (query && query !== value && filtered.length === 0) onCommit(query);
      setOpen(false);
      setQuery("");
    }
  }

  return (
    <div ref={containerRef} className="relative" onKeyDown={handleKeyDown} onBlur={handleBlur}>
      <button
        ref={triggerRef}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        data-testid={testId}
        tabIndex={0}
        className={triggerCls}
        onClick={handleTriggerClick}
        onKeyDown={handleTriggerKeyDown}
      >
        {display}
      </button>
      {open &&
        createPortal(
          <div ref={portalRef} className="z-50" style={portalStyle}>
             <input
               ref={searchInputRef}
               aria-label="搜索"
               className="mb-1 w-full rounded border border-ink/20 px-2 py-1 text-sm"
               placeholder="搜索…"
               value={query}
               tabIndex={-1}
               onChange={(e) => {
                 setQuery(e.target.value);
                 setActive(0);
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
                    setActive(i);
                    onCommit(o.value);
                    setOpen(false);
                    setQuery("");
                  }}
                >
                  {i + 1}. {o.label}
                </li>
              ))}
              {filtered.length === 0 && <li className="px-3 py-1 text-sm text-ink/50">無匹配選項</li>}
            </ul>
          </div>,
          document.body
        )}
    </div>
  );
}
