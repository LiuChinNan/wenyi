# Dialog Review Layout（停靠式雙欄，iPad Safari）

> A2UI SSOT：`./dialog-review.a2ui.json`（佈局唯一真相）。任務出處：`.trellis/tasks/09-25-dialog-review-ipad/`（frontend-map / ux-docked / arch-review / prd / design / implement）。

## 1. Scope / Trigger

- Trigger：角色面板在 iPad（768/834px）掉入 modal 底部抽屉（`useIsDesktop=min-width:1024px`），閱讀流斷裂 + `100vh` 含 Safari URL 欄被裁切。修復為 `md(768px)` 起同根停靠雙欄，殺抽屉路徑（commit `0f9daae`）。

## 2. 佈局預算（A2UI 落地）

| 區域 | 塊軸上限 | 內聯上限 | 滾動所有權 | 錨點 |
|---|---|---|---|---|
| `.dialog-review-root`（region 對話審查工作台） | `min(80dvh, 100dvh-safe-1rem)`（vh 回退同式） | — | 不滾動（`overflow:hidden` 僅 md+） | `frontend/src/App.tsx`（root 容器 + `data-testid="dialog-review-root"`）、`frontend/src/index.css`（`.dialog-review-root`） |
| `.dialog-review-tools`（toolbar：chapter-select/batch-confirm/FilterBar/BulkAssignBar + r.error） | `<=30dvh` | — | `overflow-y:auto`（工具變長只滾此區） | `App.tsx`（tools 容器）、`index.css`（`.dialog-review-tools`） |
| `.dialog-review-main`（group 對話與角色資料） | `<=70dvh`，根內剩餘空間（`md:flex-1`） | — | 不滾動 | `App.tsx`（main grid）、`index.css`（`.dialog-review-main`） |
| feed（region 對話段，`data-testid="segment-scroll-panel"`） | `<=70dvh` | `<=70vw` | `overflow:auto`（H+V 自滾） | `App.tsx`（`.dialog-segment-pane`）、`index.css`（`.dialog-segment-pane`） |
| inspector（region 角色檢視，常駐單實例，`modal:false`） | `<=70dvh` | `<=30vw` | `overflow:auto`（H+V 自滾，不推走 feed） | `App.tsx`（`.dialog-inspector-pane`）、`index.css`（`.dialog-inspector-pane`）、`frontend/src/components/CharacterInspector.tsx`（`section role="region" aria-label="角色檢視"`） |
| SaveBar（status，`aria-live="polite"`） | 內容高 + bottom safe-area | — | 不滾動（根末行 `shrink-0` + `app-safe-bottom`） | `App.tsx`（SaveBar 外層） |

- 分欄定義（僅 `@media(min-width:768px)`）：`grid-template-columns:minmax(0,1fr) minmax(14rem,30vw)`；`<768px` 單欄文檔流，不套任何高度預算與 `overflow:hidden`。
- 高度書寫順序：先 `vh`，同一選擇器在 `@supports(min-height:100dvh)`（或等效 height 判斷）覆蓋 `dvh`；safe-area 全邊 `env()`。
- Desktop 例外（`09-27-desktop-fill-viewport`）：`(hover:hover) and (pointer:fine) and (min-width:1024px) and (min-height:761px)` 時 root 改 `calc(100dvh-safe-1rem)`（vh 回退同式），內層 tools/main/segment/inspector 設 `max-height:none` 防雙層截斷；iPad（768-1023px）/窄高桌面（≥1024px 且高≤760px）維持上方 80dvh 預算。

## 3. Design Decision：殺 modal（md 768 雙欄）

**Context**：iPad 豎屏 768/834px 落在 `<1024px`，`isDesktop=false` → 右欄不渲染，改底部抽屉 + 全屏遮罩 + `aria-modal`，審查須手動開關，打斷比對。

**Options**：A. 降斷點到 `md` 常駐雙欄，刪抽屉；B. 保留抽屉但修 `dvh`/焦點陷阱。

**Decision**：選 A。抽屉的模態語義本就無焦點轉移/Escape/歸還（殘缺模態），修 B 成本更高且保留閱讀斷裂。止損：若 768px 右欄橫溢，inspector 最小寬 `14rem→13rem`，不退回抽屜。

## 4. Validation & Error Matrix

- JSX 或 CSS 出現 `useIsDesktop` / `inspectorOpen` / `aria-modal` / `role="dialog"` / `.app-inspector-drawer` / `.app-segment-scroll` 任一命中 → 抽屉殘留，刪乾淨（全域 grep 須零命中）。
- `getAllByRole("region",{name:"角色檢視"})` 長度 ≠1 → 多實例/零實例，修渲染路徑（單一常駐）。
- `queryByRole("dialog")` 非 null → 模態殘留，刪。
- 任一 pane 滾不到末項 / SaveBar 隨 pane 滾走 → 滾動所有權錯置（SaveBar 須在 main 外、根末行）。
- `<768px` 出現 `80vh` 上限或 `overflow:hidden` 根 → 預算越界（手機單欄禁套）。
- JSX 出現 `max-h-[80vh]`/`max-w-[70vw]` 等高度類 → 雙權威，收斂到 CSS。

## 5. Good / Base / Bad Cases

- Good：768×1024 無 backdrop；feed/inspector/tools 各自滾到底；聚焦對話只更新同一 inspector；SaveBar 常見。
- Base：舊 Safari 無 dvh 時 vh 回退仍 `<=80vh`、三區可達末項。
- Bad：iPad 豎屏彈底部抽屉蓋住 feed；關閉鈕滾出屏外；工具區過長推走 SaveBar。

## 6. Tests Required

- `frontend/src/App.test.tsx` iPad 停靠測試斷言點：`inspector-empty` 初始存在；`getAllByRole("region",{name:"角色檢視"})` 聚焦前後皆長度 1；`queryByRole("dialog")` 為 null；`dialog-review-root` + `segment-scroll-panel` 存在；`marker-next` 後 inspector 含預期角色（如「一郎」）。
- 命令：`tsc --noEmit`、`vitest run`、`vite build` 全綠（或 `pnpm --dir frontend {typecheck,test,build}`）。
- 真機矩陣（本地不可驗時標待驗）：768×1024、1024×768、834×1194。

## 7. Wrong vs Correct

### Wrong（JS 斷點 + 抽屉）

```tsx
// Don't：1024px JS 斷點決定單實例位置；iPad 豎屏走 modal 抽屉
const isDesktop = useIsDesktop(); // matchMedia("(min-width: 1024px)")
{isDesktop && <CharacterInspector .../>}
{!isDesktop && inspectorOpen && (
  <div className="fixed inset-0 z-30 ..." onClick={...}>
    <div role="dialog" aria-modal="true" className="max-h-[calc(100vh-6rem)] ...">
```

### Correct（md 常駐雙欄 + CSS 權威）

```tsx
// Do：單一 root 常駐雙欄；高度/滾動權威在 index.css（僅 md+ 生效）
<div className="dialog-review-root flex min-h-0 flex-col" data-testid="dialog-review-root">
  <div className="dialog-review-tools min-h-0 shrink-0 overflow-y-auto">...tools...</div>
  <div className="dialog-review-main grid min-h-0 min-w-0 gap-4 md:flex-1 md:grid-cols-[minmax(0,1fr)_minmax(14rem,30vw)]">
    <div className="dialog-segment-pane min-h-0 min-w-0 overflow-auto ..." data-testid="segment-scroll-panel">...feed...</div>
    <div className="dialog-inspector-pane min-h-0 min-w-0 overflow-auto ...">
      <section role="region" aria-label="角色檢視">...inspector...</section>
    </div>
  </div>
  <div className="app-safe-bottom shrink-0 border-t border-ink/15 bg-paper">...SaveBar...</div>
</div>
```

```css
/* Do：vh 先行，dvh 覆蓋；只在 md+ 生效 */
@media (min-width: 768px) {
  .dialog-review-root { max-height: min(80vh, calc(100vh - env(safe-area-inset-top, 0px) - env(safe-area-inset-bottom, 0px) - 1rem)); overflow: hidden; }
  .dialog-review-tools { max-height: 30vh; }
  .dialog-review-main { max-height: 70vh; }
  .dialog-segment-pane { max-height: 70vh; max-width: 70vw; }
  .dialog-inspector-pane { max-height: 70vh; max-width: 30vw; }
}
@supports (min-height: 100dvh) { @media (min-width: 768px) { /* 同組改 dvh */ } }
```

## 8. Common Mistake：JSX Tailwind 高度與 CSS 雙定義

**Symptom**：手機端也被套 `80vh` 上限 + `overflow:hidden`，內容裁切。

**Cause**：JSX 寫 `max-h-[80vh] overflow-hidden` 無 `md:` 前綴，與 CSS 同元素重複定義高度權威。

**Fix**：JSX 只留結構（`flex/min-h-0/overflow-auto`），高度/寬度/overflow 全收斂到 `index.css` `@media(min-width:768px)`；`main` 的 `flex-1` 改 `md:flex-1`。

## 9. Gotcha：`100vh` 含 Safari URL 欄

> **Warning**：iOS Safari 的 `100vh` 含 URL 欄區域，實際可見更小；抽屉/`max-h` 用裸 `100vh` 會過高裁切。根與 pane 必須 `vh` 先行、`dvh` 覆蓋整組切換，不可只切 shell。
