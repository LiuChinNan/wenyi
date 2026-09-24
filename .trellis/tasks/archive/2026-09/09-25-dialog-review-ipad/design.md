# Design — docked dialog-review（iPad Safari）

## 架構決策（GO with cuts）
- 殺 modal 抽屜路徑：刪 `useIsDesktop`、`inspectorOpen`、backdrop、`role=dialog`/`aria-modal`、關閉按鈕。
- `md(768px)` 起同屏雙欄；`<768px` 單欄文檔流，不套 80dvh 預算。
- 高度單一權威：`.dialog-review-*` CSS；`vh` 先行、`dvh` 覆蓋；safe-area 全邊。

## 佈局（mermaid）
```mermaid
classDiagram
  direction LR
  class App { +dialog route +SpeechReview state }
  class DialogReviewRoot { <<region>> max-block: 80dvh flex column }
  class ReviewTools { <<toolbar>> max-block: 30dvh overflow-y:auto }
  class DialogReviewMain { <<group>> max-block: 70dvh grid 70%/30% }
  class SegmentFeed { <<region>> overflow:auto max:70vw x 70dvh }
  class CharacterInspector { <<region>> overflow:auto max:30vw x 70dvh }
  class SaveBar { <<status>> safe-bottom }
  App *-- DialogReviewRoot
  DialogReviewRoot *-- ReviewTools
  DialogReviewRoot *-- DialogReviewMain
  DialogReviewMain *-- SegmentFeed
  DialogReviewMain *-- CharacterInspector
  DialogReviewRoot *-- SaveBar
  SegmentFeed --> CharacterInspector : focus updates character
```

## A2UI JSON（精簡）
```json
{
  "component": "DialogReviewRoot", "role": "region", "label": "對話審查工作台",
  "layout": {"direction": "column", "maxBlockSize": "min(80dvh, calc(100dvh - env(safe-area-inset-top,0px) - env(safe-area-inset-bottom,0px) - 1rem))", "overflow": "hidden"},
  "children": [
    {"component": "ReviewTools", "role": "toolbar", "maxBlockSize": "30dvh", "overflowY": "auto"},
    {"component": "DialogReviewMain", "role": "group", "maxBlockSize": "70dvh",
     "layout": {"atMinWidth": "768px", "columns": ["minmax(0,1fr)", "minmax(14rem,30vw)"]},
     "children": [
       {"component": "SegmentFeed", "role": "region", "maxInlineSize": "70vw", "maxBlockSize": "70dvh", "overflow": "auto"},
       {"component": "CharacterInspector", "role": "region", "maxInlineSize": "30vw", "maxBlockSize": "70dvh", "overflow": "auto", "modal": false}
     ]},
    {"component": "SaveBar", "role": "status", "live": "polite"}
  ]
}
```
完整版見 `research/ux-docked.md:81-140`。

## 變更面
- `App.tsx`：刪 21-37、59-60、545-580；handlePreview/handleAssign/onFocus 去 `setInspectorOpen`；390-518 收斂單根（tools 含 r.error、main 常駐雙欄、SaveBar 末行）。
- `index.css`：刪 `.app-segment-scroll`、`.app-inspector-drawer`；新增 `@media(min-width:768px)` 下 `.dialog-review-root/tools/main/segment/inspector`；保留 shell/safe-bottom/mobile-topbar/coarse-pointer。
- `CharacterInspector.tsx:65,79`：aside → 命名 region。

## 對抗性要點
- 768px 右欄約 230px、feed≥522px；右欄橫溢則 inspector 最小寬 14rem→13rem，不退回抽屜。
- dvh 不支援：vh 回退仍 `<=80vh`、三區可達末項。
- 軟鍵盤改變可視高度：dvh 重算、pane `min-h-0`、不用 JS 固定像素。
