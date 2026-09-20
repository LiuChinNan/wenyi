# Design: iPad Safari UI紧凑重构

## 边界

- 改（首版只动壳 + CSS）：`frontend/index.html`（viewport-fit + theme-color）、`frontend/src/index.css`（dvh fallback + safe-area + coarse pointer）、`frontend/src/App.tsx`（<1024 顶栏 + inspector 抽屉 + 滚动容器 dvh）。
- 不动：10 子组件内部逻辑（BulkAssignBar/FilterBar/SegmentFeed 等只调 className 透传）、审校语义、API。

## 布局目标

- `≥1024px`（含 iPad 横屏 1194）：保留现有双列，但侧栏 `w-56→w-48`、inspector `20rem→18rem` 释放 ~96px 给 Feed；视觉 diff 限 App 壳。
- `<1024px`（iPad 竖屏 820）：顶栏（书名 + dialog/glossary 分段）→ header 章节行 → Filter/Bulk 正常流换行 → Feed 单列 → inspector 为按需抽屉（聚焦段/按钮展开，关闭回 Feed）→ SaveBar sticky bottom + safe-area。

## RWD 通则（Mac / iPad 直横 / iPhone 直横，2026-09-20 定案）

- Fluid-first：宽度一律流式（`1fr`/`%`/`min-w-0`），不断点猜设备；`lg(1024px)` 只是“单列↔双列”一个折叠点，复用不断新增。
- 高度用视口单位：`100vh` 首声明 + `@supports (100dvh)` 覆盖（Safari chrome 收放跟随）；`100vw` 禁用于宽度（含滚动条致横滚）。
- 输入能力用媒体查询：`(hover:hover)` 门控 hover 装饰，`(pointer:coarse)` 放大命中；iPad 带触控板时两者并存，hover 永不藏必要操作。
- 首版验收只锁 iPad 横/竖 + 桌面回归；Mac 宽屏随双列、iPhone 直/横随单列 by construction，只验无横滚 baseline。
- 单实例渲染（2026-09-20 实证）：CSS `hidden` 在 jsdom 下仍占 DOM，桌面列 + 抽屉双 `CharacterInspector` 致单数查询挂 2 用例 → 用 `matchMedia("(min-width: 1024px)")` 条件渲染（jsdom 无 matchMedia fallback 非桌面走抽屉），任意时刻单个实例；hover/指针能力仍走 CSS 媒体查询，不断点猜输入类型。

## 关键技术决策（research 锚定）

- 视口：`min-h-screen` 保留 `100vh` 首声明，`@supports (min-height: 100dvh)` 覆盖；滚动区 `max-h-[calc(100vh-12rem)]` 同理加 dvh 版；`viewport-fit=cover` + `padding-bottom: max(0px, env(safe-area-inset-bottom))` 在 SaveBar。
- 触控：主要按钮 `min-h-[44px]`；文本输入 `text-[16px]` 防 focus zoom；hover 装饰限 `@media (hover:hover)`，不用宽度断点猜输入类型。
- 滚动：Feed 保持唯一 `overflow-y-auto` owner；SaveBar 放其外 sticky；暂不加 `overscroll-behavior`（防误杀 Safari 手势）。
- 断点：复用 `lg:` 一刀切，不新增 iPad 专属断点（Q2 推荐是）。

## Trade-off

- 抽屉 vs 常驻 inspector（小屏）：抽屉多一步展开，但保住 Feed 可读宽；审校闭环步数不变（聚焦联动已存在 `App.tsx:416-425`）。
- 不做子组件重设计：首版若动 SegmentFeed 行内按钮密度，回归矩阵翻倍——留到第二刀。

## 回滚

- 纯前端；按 `index.html → index.css → App.tsx` 逆序 revert；桌面 `≥1280` 目检 + `pnpm test` 即验。
