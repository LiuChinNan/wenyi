# Implement — docked dialog-review MVP

## 步驟
1. `App.tsx` 去抽屜：刪 `useIsDesktop`(21-37)、state(59-60)、drawer(545-580)；三處去 `setInspectorOpen`(182,198,474)；390-518 收斂 `.dialog-review-root`（tools 含 r.error、main 常駐雙欄、SaveBar 末行）。
2. `index.css`：刪 `.app-segment-scroll`、`.app-inspector-drawer`；新增 `@media(min-width:768px)` `.dialog-review-*`（vh 先、dvh 覆蓋、safe-area）。
3. `CharacterInspector.tsx:65,79` landmark 改命名 region。
4. `App.test.tsx`：補單實例 + region + 無 dialog + 聚焦更新同一 inspector。

## 不做
- 拖拽分欄、記憶欄寬、欄位重排；`<768px` 不套 80dvh。

## 驗證
```bash
pnpm --dir frontend typecheck
pnpm --dir frontend test
pnpm --dir frontend build
```
- Safari RDM + 真機：768×1024、1024×768、834×1194；無 backdrop/dialog；三區獨立滾到底；SaveBar 可見；44px；dvh 收縮不超標。
- 回滾點：任一尺寸出現橫向頁面滾動/右欄橫溢/SaveBar 被覆蓋 → 停，先記截圖，不退回抽屜（止損：inspector 最小寬降 14rem→13rem）。

## Review gates
- `trellis-check` 全量（最後一次 full-scope）→ `trellis-update-spec` → Phase 3.4 commit（本步不 commit）。
