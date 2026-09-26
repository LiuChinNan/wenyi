// 筛选/过滤控制：状态、说话人、仅未保存、类型、置信度区间、搜索。
// 筛选只高亮不隐藏（SegmentFeed 负责），此处仅管理 Filters 状态。
import type { Filters } from "../hooks/useSpeechReview";
import { EMPTY_FILTERS } from "../hooks/useSpeechReview";
import { MISC_LABEL, MISC_SPEAKER, type Character } from "../types";

interface Props {
  filters: Filters;
  setFilter: <K extends keyof Filters>(key: K, value: Filters[K]) => void;
  setFilters: (f: Filters) => void;
  roster: Character[];
}

const STATUS_OPTIONS = [
  { value: "auto", label: "自动" },
  { value: "unresolved", label: "未定" },
  { value: "confirmed", label: "已确认" },
  { value: "mixed", label: "混合" },
];

export function FilterBar({ filters, setFilter, setFilters, roster }: Props) {
  const speakerOptions = [
    ...roster.map((c) => ({ value: c.source, label: c.target || c.source })),
    { value: MISC_SPEAKER, label: MISC_LABEL },
  ];

  function reset() {
    setFilters(EMPTY_FILTERS);
  }

  return (
    <div className="flex flex-wrap items-center gap-3 rounded border border-ink/15 bg-white p-3 text-sm" data-testid="filter-bar">
      <label className="flex items-center gap-1">
        状态
        <select
          data-testid="filter-status"
          value={filters.status ?? ""}
          onChange={(e) => setFilter("status", e.target.value || null)}
          className="rounded border border-ink/20 px-1.5 py-0.5"
        >
          <option value="">全部</option>
          {STATUS_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>{o.label}</option>
          ))}
        </select>
      </label>

      <label className="flex items-center gap-1">
        说话人
        <select
          data-testid="filter-speaker"
          value={filters.speaker ?? ""}
          onChange={(e) => setFilter("speaker", e.target.value || null)}
          className="rounded border border-ink/20 px-1.5 py-0.5"
        >
          <option value="">全部</option>
          {speakerOptions.map((o) => (
            <option key={o.value} value={o.value}>{o.label}</option>
          ))}
        </select>
      </label>

      <label className="flex items-center gap-1">
        <input
          type="checkbox"
          checked={filters.dirtyOnly}
          onChange={(e) => setFilter("dirtyOnly", e.target.checked)}
          data-testid="filter-dirty"
        />
        仅未保存
      </label>

      <label className="flex items-center gap-1">
        类型
        <select
          data-testid="filter-type"
          value={filters.type ?? ""}
          onChange={(e) => setFilter("type", e.target.value || null)}
          className="rounded border border-ink/20 px-1.5 py-0.5"
        >
          <option value="">全部</option>
          <option value="dialogue">对话</option>
          <option value="narration">旁白</option>
        </select>
      </label>

      <label className="flex items-center gap-1">
        置信度
        <input
          type="number" min="0" max="1" step="0.05"
          data-testid="filter-conf-min"
          value={filters.confMin ?? ""}
          onChange={(e) => setFilter("confMin", e.target.value === "" ? null : Number(e.target.value))}
          className="w-16 rounded border border-ink/20 px-1.5 py-0.5"
        />
        –
        <input
          type="number" min="0" max="1" step="0.05"
          data-testid="filter-conf-max"
          value={filters.confMax ?? ""}
          onChange={(e) => setFilter("confMax", e.target.value === "" ? null : Number(e.target.value))}
          className="w-16 rounded border border-ink/20 px-1.5 py-0.5"
        />
      </label>

      <label className="flex flex-1 items-center gap-1 min-w-[10rem]">
        搜索
        <input
          type="search"
          data-testid="filter-search"
          placeholder="搜索段落文字…"
          value={filters.search}
          onChange={(e) => setFilter("search", e.target.value)}
          className="w-full rounded border border-ink/20 px-2 py-0.5"
        />
      </label>

      <button type="button" onClick={reset} className="text-accent underline" data-testid="filter-reset">
        重置
      </button>
    </div>
  );
}
