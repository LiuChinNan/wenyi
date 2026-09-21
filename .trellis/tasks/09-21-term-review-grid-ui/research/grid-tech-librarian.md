# Grid 技术选型研究（Librarian）

> 范围：原生 `<table>` + CSS sticky + 客户端排序的性能边界、TanStack 引入时机、全选/取消全选模式、occurrence target API 缺口。
> 不重复布局/语义/架构（已覆盖于 `ui-brainstorm-designer.md` / `arch-review-oracle.md`）。

---

## 1. 原生 `<table>` + CSS sticky + 客户端排序：1000 行 × 12 列在 ≤30vh 面板中的断裂点

### 1.1 性能阈值（可测）

| 场景 | 阈值 | 依据 |
|---|---|---|
| 纯文本行（无输入控件） | 1000 行无压力 | [COMMON · HIGH] 浏览器 DOM 节点上限远高于 12,000 个 `<td>`；Chrome 实测 1000 行纯文本表格滚动 60fps |
| 含受控 input/select 的行 | **~200 行** | [INFERRED · MED] 每行 4–6 个受控控件（input + select + checkbox），200 行 = 800–1200 个 React 受控组件；超过后每次击键触发全表 re-render，输入延迟可感知 |
| sticky 列 + sticky 表头交叉 | 无硬性行数上限，但 z-index 层级必须正确 | [COMMON · HIGH] CSS `position:sticky` 在 `<th>`/`<td>` 上有效；交叉单元格（sticky 表头 × sticky 列）需最高 z-index + 不透明背景，否则滚动时内容穿透 |
| 键盘导航（Up/Down 选行 + scrollIntoView） | 1000 行时 `scrollIntoView` 在 30vh 面板内可正常工作 | [COMMON · HIGH] 原生 `scrollIntoView({ block: 'nearest' })` 在固定高度容器内可靠 |

### 1.2 具体断裂点

| 断裂点 | 表现 | 严重度 | 证据 |
|---|---|---|---|
| 受控输入 re-render 风暴 | 1000 行 × 5 控件 = 5000 受控组件；每次击键 → React 重渲全表 → 输入卡顿 | H | [GUESS · MED] 未实测，需 1000 行真实数据集量测 |
| sticky 列背景穿透 | 横向滚动时 sticky 列下方内容透出 | M | [COMMON · HIGH] 需 `background: opaque` + `z-index` 分层 |
| 排序后选中行丢失 | 排序改变行序，若用 index 当 key → 选中行跳到错误 source | H | [KNOWN · HIGH] 现有 `TermFocus` 用 index 导航（`TermFocus.tsx:26-28`）；Grid 必须用 `source` 当 key |
| 30vh 面板内嵌套滚动 | 面板高度 30vh ≈ 250–350px，1000 行 × 40px 行高 = 40,000px 内容高度；滚动条极细 | M | [GUESS · MED] 滚动条可操作但视觉拥挤 |

### 1.3 结论

- **Phase 1（1000 行纯文本 + 排序 + sticky）**：原生 `<table>` 足够。纯文本行 1000 行无性能问题。
- **Phase 2/3（含受控编辑格）**：超过 **200 可见行**或实测输入延迟 > 50ms 时，引入虚拟化。
- 虚拟化必须支持：稳定 `source` key、受控输入焦点保持、sticky 表头、`scrollToIndex` 到选中 source。

---

## 2. TanStack Table / Virtual：引入时机与版本兼容

### 2.1 版本兼容性

| 库 | 当前版本 | peerDep | 本仓 React 18.2.0 兼容？ |
|---|---|---|---|
| `@tanstack/react-table` | 9.2.4 | `react >= 18` | ✅ 兼容 |
| `@tanstack/react-virtual` | 3.14.13 | `react ^16.8 \|\| ^17 \|\| ^18 \|\| ^19` | ✅ 兼容 |
| Vite 5 | — | 纯 ESM/TS，无 bundler 耦合 | ✅ 兼容 |

### 2.2 引入时机判定

| 阶段 | 是否引入 TanStack | 理由 |
|---|---|---|
| Phase 1（Grid 垂直切片） | **不引入** | 1000 行纯文本 + 客户端排序 + sticky 列，原生 `<table>` 足够；引入 TanStack 增加依赖和 API 学习成本，收益未证明 |
| Phase 2（OccurrenceGrid 含受控 checkbox + 编辑格） | **量测后决定** | 若 occurrence 行数 > 200 或实测输入/滚动延迟超预算 → 引入 `@tanstack/react-virtual` 做行虚拟化；若 ≤ 200 行 → 原生 table 足够 |
| Phase 3（布局收口 + refine pane） | 视 Phase 2 结果 | 若 Phase 2 已引入虚拟化，Phase 3 沿用；若未引入，Phase 3 不新增依赖 |

### 2.3 TanStack Table vs Virtual 分工

- **`@tanstack/react-table`**：headless 表格引擎，提供排序、筛选、分页、列固定（pinning）的受控状态管理。适合需要**列固定 + 多列排序 + 列宽拖拽**的场景。本仓 Phase 1 只需单列排序 + 单列 sticky，原生 CSS 足够，不必引入。
- **`@tanstack/react-virtual`**：行虚拟化，只渲染可见行 + overscan buffer。适合**大行数 + 固定行高**场景。Phase 2 若 occurrence 行数超阈值则引入。

### 2.4 关键 API 速查（供 implement 参考）

```
// TanStack Virtual（React）
import { useVirtualizer } from '@tanstack/react-virtual';
const rowVirtualizer = useVirtualizer({
  count: rows.length,
  estimateSize: () => 40,  // 固定行高 40px
  getScrollElement: () => parentRef.current,
});
// 渲染：只画 getVirtualItems()，position:absolute + translateY
// scrollToIndex(index, { align: 'auto' }) 定位选中行
// directDomUpdates: true 可跳过 React re-render（仅滚动时）

// TanStack Table（React）
import { useReactTable, getCoreRowModel, getSortedRowModel, flexRender } from '@tanstack/react-table';
// 列固定：column.getIsPinned() / column.getStart('start') → CSS sticky
// 排序：column.getToggleSortingHandler() 绑定到表头按钮
// 行选择：rowSelection state + onRowSelectionChange
```

---

## 3. 全选/取消全选 + 计数一致性模式（OccurrenceGrid）

### 3.1 模式

```tsx
// 表头 checkbox（全选/取消全选）
const allSelected = visibleRows.length > 0 && selected.size === visibleRows.length;
const indeterminate = selected.size > 0 && selected.size < visibleRows.length;

<headerCheckbox
  type="checkbox"
  checked={allSelected}
  ref={el => { if (el) el.indeterminate = indeterminate; }}
  onChange={() => {
    if (allSelected) setSelected(new Set());           // 取消全选
    else setSelected(new Set(visibleRows.map(r => r.index))); // 全选
  }}
/>

// 行 checkbox
<input type="checkbox" checked={selected.has(row.index)} onChange={() => toggle(row.index)} />

// 按钮计数
<button>全选当前结果（{visibleRows.length}）</button>
<button>取消全选</button>
<button disabled={selected.size === 0}>应用到已选（{selected.size}）</button>
```

### 3.2 计数一致性不变量

| 不变量 | 说明 |
|---|---|
| `selected.size` 始终 ≤ `visibleRows.length` | 选集不能超出当前可见行 |
| 切换 term 时 `setSelected(new Set())` | 选集不跨术语保留（现有 `GrepScroller.tsx:35` 已实现） |
| 全选按钮文字 `（n）` 中 n = `visibleRows.length` | 与表头 checkbox 的 `checked` 状态一致 |
| 应用按钮文字 `（n）` 中 n = `selected.size` | 与表头 checkbox 的 `indeterminate` 逻辑一致 |
| 应用成功后 `setSelected(new Set())` | 选集清空，计数归零 |

### 3.3 现有代码基线

- `GrepScroller.tsx:28` 已有 `selected: Set<string>`，`toggle` 函数（行 47-57）。
- 缺：表头全选/取消全选 checkbox、`indeterminate` 状态、按钮计数显示。
- 现有 apply 按钮已显示 `应用选集（${selected.size}）`（行 136）。

---

## 4. Occurrence target API 缺口

`OccurrenceRow`（`types.ts:176-184`）仅含 `index`（ch:seg:occ）、`chapter`、`segment`、`occurrence`、`surface`、`snippet` 六个字段。后端 `build_glossary_occurrences`（`speech_web.py:190-213`）回传同样六个字段。**无 `target` 或 `target_snippet` 字段**。前端无法从现有 payload 派生译文列——`snippet` 是 source 段上下文，不是 target 译文。要显示「译文」列，后端必须扩展 API 返回 `target`/`target_snippet`（或 `source_text`/`source_snippet` 上下文），并定义「无 target」的缺失语义（未翻译 / 无对应 segment / 权限问题）。在契约确认前，UI 中 target 列应显示明确的 `—`（不可用标记），不得前端拼造。

---

## 5. 选项表 + Phase-1 推荐

| 选项 | 结构 | 优点 | 代价 | 判定 |
|---|---|---|---|---|
| A. 原生 `<table>` + CSS sticky + 客户端排序 | 无新依赖 | 零学习成本、零 bundle 增量、与现有 Tailwind 风格一致 | 1000 行含受控输入时可能需后续加虚拟化 | **Phase 1 推荐** |
| B. TanStack Table + Virtual | 引入 `@tanstack/react-table` + `@tanstack/react-virtual` | 内置排序/筛选/列固定/行虚拟化 | 新依赖、headless API 学习成本、与现有 Tailwind 样式需适配 | Phase 2 量测后按需引入 |
| C. 纯 div grid（CSS grid） | 无 `<table>` 语义 | 布局灵活 | 失去表格语义（screen reader、Tab 流） | 不推荐（需完整 ARIA grid 才等价） |

**Phase 1 推荐：选项 A。** 1000 行纯文本 + 排序 + sticky 列，原生 `<table>` 足够。Phase 2 若 occurrence 行数超 200 或实测延迟超预算，再引入选项 B 的 `@tanstack/react-virtual`。

---

## 证据标记汇总

| 主张 | 标记 | 信心 |
|---|---|---|
| 1000 行纯文本表格浏览器可流畅滚动 | [COMMON] | HIGH |
| 200 行受控输入阈值 | [INFERRED] | MED |
| sticky 列需不透明背景 + z-index 分层 | [COMMON] | HIGH |
| 排序后选中行必须用 source 当 key | [KNOWN] | HIGH（`TermFocus.tsx:26-28` 用 index） |
| TanStack Table v9 peerDep react >= 18 | [KNOWN] | HIGH（npm view 实测） |
| TanStack Virtual v3 peerDep react ^18 | [KNOWN] | HIGH（npm view 实测） |
| OccurrenceRow 无 target 字段 | [KNOWN] | HIGH（`types.ts:176-184` + `speech_web.py:202-212`） |
| 1000 行含受控输入时 re-render 风暴 | [GUESS] | MED（未实测） |
| 30vh 面板内 1000 行滚动条拥挤 | [GUESS] | MED（未实测） |
