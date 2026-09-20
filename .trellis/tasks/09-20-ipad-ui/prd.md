# iPad Safari UI紧凑重构

## Goal

iPad Safari（横屏优先、竖屏可用）上完成说话人审校闭环：无横向滚动、控件可触达、面板不溢出；改动小、桌面回归零差异感。

## 第一性原理

- 根本问题：桌面双列常驻布局（`App.tsx:309 w-56` + `404 lg:grid-cols-[1fr_20rem]`）在 810–1194px 视口下挤压 Feed；Safari `100vh` 含工具栏导致底部 SaveBar 被遮；小按钮在触屏上难命中。
- 最小机制：断点折叠（toolbar→顶栏/抽屉，inspector→按需展开）+ Safari 视口修正 + 触控命中放大；不重写审校语义。
- 对抗性注记：若做成“全新移动端设计”，blast radius 覆盖全部 10 组件 + 3 测试；应压缩为 CSS/布局层手术，行为逻辑零改。

## 现状 code-review 锚点（Standards/Spec 双轴初筛）

- `App.tsx:307-331`：`flex min-h-screen` + `w-56` 固定侧栏 → iPad 竖屏（820px）内容区仅 ~600px，Feed 表格/批量栏换行溢出。Spec 上缺响应式需求。
- `App.tsx:404-405`：`lg:` 断点 1024，iPad 竖屏 810 落到单列但 inspector 被挤到 Feed 下方超长页；横屏 1194 虽双列但 `20rem` inspector + 侧栏吃掉 ~540px。
- `App.tsx:405`：`max-h-[calc(100vh-12rem)]` → iOS Safari `100vh` 含地址栏/工具栏，实际可视区更小，SaveBar 可能被遮；需 `100dvh` + fallback。
- `index.html:5`：缺 `viewport-fit=cover`，缺 `theme-color`；安全区未处理。
- `index.css`：`focus-visible` 对比 OK；但触控目标多为 `px-3 py-1.5 text-sm`（~32px 高），低于 44px 指南。
- `BulkAssignBar/FilterBar/SegmentFeed`：多 filter  Chip + 正则输入 + 批量按钮同行 `flex-wrap`，iPad 下换行后页头超高，挤占 Feed。

## Requirements

- R1（断点折叠）：`<1024px` 侧栏收成顶栏（书名 + dialog/glossary 分段控件）；inspector 默认收起，聚焦段时以抽屉/折叠面板展开，不与 Feed 抢宽。
- R2（视口）：`viewport` 加 `viewport-fit=cover`；滚动区改 `100dvh`（带 `100vh` fallback）+ `env(safe-area-inset-*)` padding；SaveBar sticky bottom 可见。
- R3（触控）：主要按钮/选项触控高 ≥44px（`min-h-[44px]`），select/combobox 在 iPad 不缩放（`text-[16px]` 防 Safari focus zoom）。
- R4（减量不减能）：不删审校能力；只做折叠/密度开关（如 inspector 默认折叠、批量栏收起“高级”），竖屏无横向滚动（`min-w-0 + overflow-x-clip`）。
- R5（桌面零回归）：`≥1280px` 视觉与现一致；`App.test.tsx` 等现有测试不改断言（必要时只加 iPad 断点用例）。

## geju 格局判断（大胆假设）

- Thesis：杀“常驻三区”（侧栏+Feed+inspector 同屏）模型，改“单任务流”（一次只做一件事：审段 → 查人 → 批量），移动端按步骤切，桌面按断点渐进增强。confidence medium。
- Trap：兼容 worship——怕动桌面布局而不敢折叠；实为内部 UI，无外部契约，桌面大屏可像素级保留。
- Kill list：`w-56` 常驻侧栏（<1024 时）、inspector 常驻右列（<1024 时）、`100vh` 硬编码。

## goudi 落地（小心求证）

- Verdict：shrink —— 首刀只做 App 壳 + CSS（R1–R2），不动 10 子组件内部。
- First proof：iPad 横/竖屏截图 + 无横向滚动 + SaveBar 可见；`pnpm typecheck/test` 绿。
- Falsifier：若折叠后审校步数增加 >1 步或桌面 diff 超 5 文件，回退到纯 CSS 密度补丁。
- Stop rule：子组件重写一律不进首版。

## Acceptance Criteria

- [ ] iPad Safari 横屏（~1194）双区可用无横滚；竖屏（~820）单列 + 顶栏 + inspector 抽屉。
- [ ] 旋转/地址栏收缩时 SaveBar 不被遮；双指缩放外无意外 focus zoom。
- [ ] 触控目标抽查（批量确认/指派/保存）≥44px。
- [ ] `pnpm typecheck && pnpm test` 绿；桌面 Chrome 目检无变化。

## Out of scope

- PWA/离线、手势、深色模式；子组件视觉重设计（首版不动）。
- 后端/API 改动（归 bind-tailscale）。

## Decision Q2（2026-09-20 主上定案：RWD）

- Fluid-first RWD，不做设备专属布局：流式网格（`1fr`）+ 视口相对单位（dvh/vh fallback、safe-area）+ 能力查询（`(hover:hover)`/`(pointer:coarse)`），不断点猜设备（Split View/Stage Manager 下宽度不定，iPad UA 检测禁用）。
- 断点只复用 `lg(1024px)` 一刀：≥1024 双列，以下单列+抽屉；iPhone 直/横同走 <1024 单列，首版只保证无横滚 baseline 可用，不做手机专属优化。
- `vw` 慎用：`100vw` 含滚动条宽致横向溢出，宽度一律 `%`/`fr`，视口单位只用于高度（dvh）。

## Open questions

- 无（Q2 已定案 RWD fluid-first，见上）。
