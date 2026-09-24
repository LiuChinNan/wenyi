# dialog-review iPad Safari 佈局審查

## Goal
iPad Safari 上角色面板不再是 modal 底部抽屜；對話 grid + 角色面板同根停靠、各自獨立滾動、閱讀流不斷裂。

## Requirements
- 同一 `.dialog-review-root` 內同時渲染 SegmentFeed + CharacterInspector；刪除 backdrop、`role="dialog"`、`aria-modal`、抽屜開關態（`inspectorOpen`、`useIsDesktop`）。
- V 堆疊：tools（chapter header + error + FilterBar + BulkAssignBar）`<=30dvh` 內部 `overflow-y-auto`；main `<=70dvh`；SaveBar 根末行固定、非滾動、`app-safe-bottom`。
- H 分欄（`>=768px`）：feed `<=70vw/70dvh` `overflow:auto`；inspector `<=30vw/70dvh` `overflow:auto`，`minmax(0,1fr) minmax(14rem,30vw)`。
- 高度以 `vh` 先行、`@supports(height:100dvh)` 覆蓋 `dvh`；safe-area 全邊；coarse-pointer 44px 保留。
- `<768px` 不套 80dvh/`overflow:hidden`，保留單欄文檔流。
- CharacterInspector 僅改 landmark 為命名 `region`，不動欄位/順序/轉換。

## Constraints
- 最小修改：不動 `useSpeechReview`、角色匹配、SegmentFeed 業務回調、術語分支、左 toolbar。
- 高度/滾動單一權威收斂到 `.dialog-review-*` CSS，不再 JSX Tailwind + CSS 雙定義。
- 不新增可拖拽分欄、記憶欄寬、欄位重排。

## Acceptance Criteria
- [ ] 768×1024、1024×768、834×1194 無 backdrop、無 dialog role；feed/inspector/tools 各自滾到末項；SaveBar 可見不隨 pane 滾走
- [ ] 聚焦/預覽/指派只更新同一常駐 inspector，不遮擋 feed
- [ ] `pnpm --dir frontend typecheck && pnpm --dir frontend test && pnpm --dir frontend build` 綠
- [ ] App.test 覆蓋：單一常駐 inspector、`region[角色檢視]` 存在、`queryByRole(dialog)` 為 null
