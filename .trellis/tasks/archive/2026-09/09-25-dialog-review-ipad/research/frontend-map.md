# Dialog Review 前端地图（iPad Safari 角色面板变弹窗）

> 探索结论：角色面板（CharacterInspector）在 <1024px 视口下从「常驻右栏」切换为「底部抽屉弹窗」。iPad 多数尺寸落在 <1024px，故角色面板表现为弹窗，且受 100vh/dvh、safe-area、coarse-pointer 影响而难用。

## 1. 相关文件清单（repo 相对路径 + 关键符号）

| 文件 | 关键符号 / 职责 |
|---|---|
| `frontend/src/App.tsx` | `App`（主入口）、`useIsDesktop`（matchMedia 断点）、`findChapterCharacter`、`routeFromHash`、`handlePreview`/`handleAssign`/`onFocus`（打开 inspector）、抽屉渲染块 |
| `frontend/src/components/CharacterInspector.tsx` | `CharacterInspector`（角色面板本体，三段：Dialog keys / Global info / Chapter info）；`PRAGMATIC_KEYS`、`CHAPTER_STYLE_KEYS`、`renderRecordFields`、`toDisplay` |
| `frontend/src/components/SegmentFeed.tsx` | `SegmentFeed`（对话段 feed/网格）、`effectiveSpeaker`、`genderOf`；`onPreview/onAssign/onMarkNarration/onConfirm/onFocus` |
| `frontend/src/components/FilterBar.tsx` | `FilterBar`（筛选工具条） |
| `frontend/src/components/BulkAssignBar.tsx` | `BulkAssignBar`（批量 TERM 指派工具条） |
| `frontend/src/components/SaveBar.tsx` | `SaveBar`（保存/撤销工具条） |
| `frontend/src/hooks/useSpeechReview.ts` | `useSpeechReview`（对话审查状态：chapters/chapter/filters/dirty/inspectorChar/stale/saving）、`isDialogue`/`isPending`/`matchesFilters`/`pendingMarkers`/`bulkHits`/`buildBatchConfirmOps` |
| `frontend/src/hooks/useGlossaryReview.ts` | `useGlossaryReview`（术语审查状态，非本任务焦点） |
| `frontend/src/types.ts` | `Character`、`Segment`、`ChapterPayload`（含 `roster`/`chapter_characters`/`chapter_style`）、`DirtyOp`、`BatchOperation` |
| `frontend/src/index.css` | `.app-shell`、`.app-segment-scroll`、`.app-inspector-drawer`、`.app-safe-bottom`、`.app-mobile-topbar`、`@supports (min-height: 100dvh)`、`@media (pointer: coarse)`、`@media (hover: hover)` |
| `frontend/tailwind.config.js` | 仅扩展颜色（ink/paper/accent）；断点用 Tailwind 默认（`lg`=1024px） |
| `frontend/src/api.ts` | `fetchBook`/`fetchChapter`/`submitBatch`（数据源） |

## 2. 布局结构（ASCII 树）

```
App (App.tsx:343)
└─ .app-shell (flex)
   ├─ <aside> 左侧 Toolbar（lg 才显示，lg:w-48/xl:w-56）  [App.tsx:346]
   │    书名 + 对话/术语 两分支按钮
   ├─ <main> (flex-1)
   │    ├─ <header> 移动顶栏（lg:hidden，app-mobile-topbar）  [App.tsx:371]
   │    ├─ route === "dialog" 分支  [App.tsx:390]
   │    │    ├─ <header> 章节 select + 批量确认  [App.tsx:393]
   │    │    ├─ FilterBar（筛选工具条）  [App.tsx:432]
   │    │    ├─ BulkAssignBar（批量 TERM 工具条）  [App.tsx:438]
   │    │    ├─ 双列网格  [App.tsx:460]
   │    │    │    grid: lg:grid-cols-[minmax(0,1fr)_18rem] xl:..._20rem
   │    │    │    ├─ 左列：.app-segment-scroll（对话段 feed/网格）
   │    │    │    │    └─ SegmentFeed  [App.tsx:461-489]
   │    │    │    └─ 右列：{isDesktop && ...}  [App.tsx:490-499]
   │    │    │         max-h-[calc(100vh-12rem)] overflow-y-auto
   │    │    │         └─ CharacterInspector（常驻右栏，桌面双列）
   │    │    └─ SaveBar（.app-safe-bottom）  [App.tsx:505-518]
   │    └─ route === "glossary" 分支：TermReviewWorkbench  [App.tsx:520-543]
   └─ 抽屉弹窗（仅 route==="dialog" && !isDesktop && inspectorOpen）  [App.tsx:545-580]
        fixed inset-0 z-30 flex items-end bg-ink/20 p-3  ← 全屏遮罩 + 底部抽屉
        └─ .app-inspector-drawer (role="dialog" aria-modal="true")
             max-h-[calc(100vh-6rem)]  ← 100vh 问题
             └─ CharacterInspector（同一组件，弹窗形态）
```

## 3. 角色面板为何在 iPad 变弹窗（触发链 + 证据）

**触发机制（核心）**：`useIsDesktop()`（App.tsx:23-37）用 `window.matchMedia("(min-width: 1024px)")` 判定。
- `isDesktop=true`（≥1024px）→ 渲染常驻右栏（App.tsx:490-499），CharacterInspector 作为双列网格右列。
- `isDesktop=false`（<1024px）→ 右栏不渲染，改由底部抽屉弹窗承载（App.tsx:545-580），且需 `inspectorOpen=true` 才显示。

**iPad 视口宽度对照**（Safari 逻辑像素）：
- iPad 10.2" 竖屏 768px / 横屏 1024px
- iPad Pro 11" 竖屏 834px / 横屏 1194px
- iPad Pro 12.9" 竖屏 1024px / 横屏 1366px

结论：iPad 竖屏（768/834px）与 10.2" 横屏边缘（1024px 恰好命中桌面）之外，多数 iPad 使用场景落在 <1024px → 走抽屉弹窗路径。

**为何「难用」（iPad Safari 相关代码证据）**：
1. **100vh 问题**：抽屉 `max-h-[calc(100vh-6rem)]`（App.tsx:555）+ CSS `.app-inspector-drawer { max-height: calc(100vh - 2rem) }`（index.css:34-37）。iOS Safari 的 `100vh` 含 URL 栏区域，实际可见视口更小 → 抽屉过高，内容被裁切、关闭按钮可能滚出屏外。
2. **dvh 回退**：`@supports (min-height: 100dvh)`（index.css:62-74）把 shell/scroll/drawer 切到 `100dvh`。旧版 iPad Safari 对 `dvh` 支持不一致，回退不生效时仍用 100vh。
3. **全屏遮罩 + 模态**：抽屉外层 `fixed inset-0 z-30 bg-ink/20`（App.tsx:547）盖住整个对话 feed；`role="dialog" aria-modal="true"`（App.tsx:556-558）。审查时想看角色信息须手动开/关弹窗，打断阅读流。
4. **coarse pointer**：`@media (pointer: coarse)`（index.css:76-94）把按钮/输入框 min-height 提到 44px、输入框字号 16px（防 iOS 缩放）。抽屉「关闭」按钮（App.tsx:562-568）在触屏上偏小，命中区不足。
5. **safe-area**：`.app-inspector-drawer { padding-bottom: max(0.75rem, env(safe-area-inset-bottom, 0px) }`（index.css:34-37）。iPad 有 Home 指示条，底部抽屉需 safe-area 内边距，否则内容贴边。

**状态位置（第 4 点）**：
- 对话上下文状态集中在 `useSpeechReview`（hooks/useSpeechReview.ts:122-265）：`chapters`/`chapter`/`filters`/`dirty`/`inspectorChar`/`stale`/`saving`。
- 角色信息：`r.chapter.roster`（全局角色）、`r.chapter.chapter_characters`（章快照）、`r.chapter.chapter_style`（章风格 7 键）——见 types.ts:51-64 `ChapterPayload`。
- 面板打开态 `inspectorOpen` 是 `App` 组件本地 state（App.tsx:59），非 hook 状态；`inspectorChar` 在 hook 内（useSpeechReview.ts:129）。
- 抽屉显隐由 `inspectorOpen` 控制；`handlePreview`/`handleAssign`/`onFocus` 会 `setInspectorOpen(true)`（App.tsx:179-199, 472-482）。

## 4. 修复方向提示（供后续 implement 参考，非本 lane 职责）
- 断点 1024px 对 iPad 偏大：可考虑把「桌面双列」断点降到 `md`(768px) 或 `lg` 之下，让 iPad 竖屏也能常驻右栏而非弹窗。
- 100vh → 优先 `100dvh`（现代 iPad Safari 已支持），并保留 100vh 回退。
- 抽屉改非模态/可常驻侧栏，或加「保持打开」选项，减少开/关摩擦。
- coarse-pointer 命中区、safe-area 内边距已部分处理，需实测 iPad 真机验证。
