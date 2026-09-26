// 行内说话人选择器：仅显示角色 target 繁中名（target 撞名时以 (source) 消歧）。
// 移动候选 = 预览（联动 inspector，不产生 dirty）；Enter 确认 = 生成 assign 脏操作。
import { useEffect, useMemo, useRef, useState } from "react";
import { MISC_LABEL, MISC_SPEAKER, type Character } from "../types";

interface Props {
  segmentIndex: number | string;
  currentSpeaker: string | null;
  roster: Character[];
  onPreview: (source: string | null) => void;
  onConfirm: (source: string) => void;
  tabbable?: boolean;
  testId?: string;
  ariaLabel?: string;
  emptyLabel?: string;
}

// 與選單共用：顯示 target 全名；target 撞名時加 source，寫入值仍為 source。
// MISC 為虛擬選項，roster 無此 source 時回 MISC_LABEL（09-26-misc-speaker-dropdown）。
export function speakerDisplayLabel(source: string, roster: Character[]): string {
  if (source === MISC_SPEAKER) return MISC_LABEL;
  const character = roster.find((item) => item.source === source);
  if (!character) return source;
  const target = character.target || character.source;
  const duplicate = roster.filter((item) => (item.target || item.source) === target).length > 1;
  return duplicate ? `${target} (${character.source})` : target;
}

export function SpeakerCombobox({
  segmentIndex,
  currentSpeaker,
  roster,
  onPreview,
  onConfirm,
  tabbable = true,
  testId,
  ariaLabel,
  emptyLabel = "未定",
}: Props) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [query, setQuery] = useState("");
  const listRef = useRef<HTMLUListElement>(null);

  // 选项：角色 target 全名 + source 值；target 重复时追加 (source) 消歧。
  // useMemo 稳定引用：否则每次渲染新数组会触发下方定位 effect，把方向键导航重置回当前说话人。
  // MISC 虚拟选项置尾（09-26-misc-speaker-dropdown）：roster 空也显示。
  const options = useMemo(
    () => {
      const rosterOptions = roster.map((c) => ({ label: speakerDisplayLabel(c.source, roster), value: c.source }));
      return [...rosterOptions, { label: MISC_LABEL, value: MISC_SPEAKER }];
    },
    [roster],
  );
  const filtered = useMemo(
    () => (query ? options.filter((o) => o.label.toLowerCase().includes(query.toLowerCase())) : options),
    [query, options],
  );

  // 打开时定位到当前说话人
  useEffect(() => {
    if (!open) return;
    const idx = options.findIndex((o) => o.value === currentSpeaker);
    setActive(idx >= 0 ? idx : 0);
  }, [open, currentSpeaker, options]);

  // 移动候选 → 预览（联动 inspector）
  useEffect(() => {
    if (open && filtered[active]) {
      onPreview(filtered[active].value);
    }
  }, [active, open, filtered, onPreview]);

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((a) => Math.min(a + 1, filtered.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => Math.max(a - 1, 0));
    } else if (open && /^[1-9]$/.test(e.key)) {
      const option = filtered[Number(e.key) - 1];
      if (option) {
        e.preventDefault();
        onConfirm(option.value);
        setOpen(false);
      }
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (filtered[active]) {
        onConfirm(filtered[active].value);
        setOpen(false);
      }
    } else if (e.key === "Escape") {
      e.preventDefault();
      setOpen(false);
    }
  }

  const current = options.find((o) => o.value === currentSpeaker);

  return (
    <div className="relative inline-block" onKeyDown={onKeyDown}>
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel ?? `段 ${segmentIndex} 说话人`}
        data-testid={testId ?? `speaker-combo-${segmentIndex}`}
        tabIndex={tabbable ? 0 : -1}
        className="min-w-[7rem] rounded border border-ink/20 bg-white px-2 py-1 text-sm"
        onClick={() => {
          setOpen((o) => !o);
          setQuery("");
        }}
      >
        {current?.label ?? emptyLabel}
      </button>
      {open && (
        <div className="absolute z-10 mt-1 w-56">
          <input
            aria-label="搜索角色"
            className="mb-1 w-full rounded border border-ink/20 px-2 py-1 text-sm"
            placeholder="搜索角色…"
            value={query}
            autoFocus
            tabIndex={-1}
            onChange={(e) => {
              setQuery(e.target.value);
              setActive(0);
            }}
          />
          <ul
            ref={listRef}
            role="listbox"
            className="max-h-52 overflow-auto rounded border border-ink/20 bg-white py-1"
          >
            {filtered.map((o, i) => (
              <li
                key={o.value}
                role="option"
                aria-selected={i === active}
                tabIndex={-1}
                data-testid={`speaker-option-${segmentIndex}-${i}`}
                className={`px-3 py-1 text-sm ${i === active ? "bg-accent-soft" : ""}`}
                onMouseDown={(e) => {
                  e.preventDefault();
                  setActive(i);
                  onConfirm(o.value);
                  setOpen(false);
                }}
              >
                {i + 1}. {o.label}
              </li>
            ))}
            {filtered.length === 0 && <li className="px-3 py-1 text-sm text-ink/50">无匹配角色</li>}
          </ul>
        </div>
      )}
    </div>
  );
}
