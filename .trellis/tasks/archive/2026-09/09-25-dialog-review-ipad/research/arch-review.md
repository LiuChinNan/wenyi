# Dialog review iPad 架構審查（oracle lane 落檔）

決策：GO with cuts — `md`(768px) 起同屏雙欄，刪除抽屜路徑。

## Cuts
- 殺：`useIsDesktop`、inspectorOpen、backdrop、`role="dialog"`、`aria-modal`、關閉按鈕（App.tsx:21-37,59-60,545-580）
- 合併：高度與滾動收斂到新 `.dialog-review-*` CSS；不再 JSX Tailwind max-h + CSS 各自定義
- 分離：`<768px` 不納入 80dvh 停靠預算，保留單欄文檔流；iPad MVP 從 768px 開始
- 保留：`r.inspectorChar`、onFocus 聯動、SaveBar、CharacterInspector 欄位、coarse-pointer 44px

## HIGH
1. iPad 豎屏必進模態抽屜：useIsDesktop 固定 `min-width:1024px`（App.tsx:21-37,490-499,545-580）
2. drawer 高度雙權威衝突：JSX `max-h-[calc(100vh-6rem)]` vs CSS `max-height:calc(100vh-2rem)`，後者覆蓋前者（App.tsx:555、index.css:34-37,62-74）
3. max-height root + flex-1 不保證滾動預算：md+ root 應有確定 block-size，需真機矩陣確認（ux-docked.md:161-191）

## MED
4. 刪抽屜刪完整狀態鏈：inspectorOpen state（App.tsx:59）、三處打開（:182,198,474）、條件渲染（:545）
5. 模態語義無鍵盤生命週期：有 role/aria-modal，無焦點轉移/Escape/歸還（App.tsx:545-579）— 刪模態比補陷阱更小
6. 測試未保護常駐單實例：僅指派後斷言出現（App.test.tsx:198-211）

## LOW
7. CharacterInspector 非佈局所有者：僅內容 aside（:62-192）；最小改 landmark 為命名 region（:65,79）

## 最小增量
- App.tsx：刪 useIsDesktop/state/drawer；handlePreview/handleAssign/onFocus 僅刪 setInspectorOpen；收斂單一 `.dialog-review-root`（tools 含 r.error、main 常駐 feed+inspector、SaveBar 根末行非滾動）
- index.css：刪 `.app-segment-scroll`、`.app-inspector-drawer`；僅 `@media(min-width:768px)` 新 `.dialog-review-*`（vh 先、dvh 覆蓋）；`<768px` 不設 overflow:hidden/80dvh
- CharacterInspector.tsx：僅 landmark 語義，不動欄位

## 驗證
pnpm --dir frontend typecheck / test / build；補單實例 + region + 無 dialog 斷言；768x1024、1024x768、834x1194 真機矩陣（無 backdrop、雙欄獨立滾到底、SaveBar 可見、44px、dvh 收縮不超標）
