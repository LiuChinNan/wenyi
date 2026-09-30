# Frontend Development Guidelines

> 本專案前端實作契約（actual conventions，附 `file:line` 錨點）。

---

## Overview

`frontend/src` 為說話人審校 Web（`speech_web.py` 靜態資產 + 單書 JSON API）。本目錄收斂 iPad Safari 可用的佈局契約：停靠式雙欄、高度單一權威、vh 先行 dvh 覆蓋。

## 審查互動慣例（2026-09-26 speaker-ui-tweaks）

- **建議區跳過 Tab**：`RuleSuggestion` 套用按鈕/摘要（`RuleSuggestion.tsx:60,80`）、`SpeakerCombobox` 搜尋框與選項（`SpeakerCombobox.tsx:121,137`）一律 `tabIndex={-1}`；滑鼠/觸控照常可點。Tab 只走段間 combobox（待審段）與 marker 導航/保存欄。
- **下拉數字快選**：所有角色下拉（行內 + Bulk 共用 `SpeakerCombobox`）顯示 `1. label`（過濾後重編，`SpeakerCombobox.tsx:147`）；打開時按 `1-9` 直接確認免 Enter，`>9` 走方向鍵/滑鼠；寫入值仍為 source。
- **保存後回焦**：`saveAll` 回 boolean（`useSpeechReview.ts`），成功與 bulk apply 後回焦原段 combo（`App.tsx:42,92`）；段不在渲染集時退到 `marker-next`；stale/409 不回焦。

### Convention: 下拉數字快選的護欄

**What**：數字鍵處理必須以 `open &&` 為前提，且只收 `1-9` 單字元；前綴編號按過濾後可見順序從 1 起算。

**Why**：下拉關閉時數字鍵是搜尋框/頁面的正常輸入，放行會誤觸指派；`>9` 無快選是刻意為之（兩位數前綴與連打難以區分）。

**Wrong vs Correct**：

```tsx
// Wrong：關閉時按 3 也會指派
} else if (/^[1-9]$/.test(e.key)) {

// Correct：只在打開時響應（SpeakerCombobox.tsx）
} else if (open && /^[1-9]$/.test(e.key)) {
```

**Tests Required**（`App.test.tsx` 斷言點）：Tab 不停留建議按鈕/搜尋框；打開下拉按 `3` 指派第 3 候選並關閉；搜尋過濾後編號重排；保存成功回焦原段 combo；stale 不回焦。

### Convention: combobox 開合契約（2026-09-30，`ComboboxInput.tsx` 兩次返工教訓）

**What**：button 觸發器恆顯當前值（永不清空）；容器級 blur（`relatedTarget` 在內不關）＋外點必關；自由輸入僅值變更才 commit；搜尋框/選項 `tabIndex={-1}`；選項 `i+1.` 編號＋1-9 快選（與上條慣例同）。

**Why**：input 觸發＋內搜尋框 `autoFocus` 搶焦＝開即關（真機必現、jsdom 測不出）；`defaultValue` 非受控＝commit 後不刷新。

**Wrong vs Correct**：

```tsx
// Wrong：focus 清空＋失焦不關
<input defaultValue={value} onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} />
// Correct：button 恆顯＋容器級 blur
<button aria-haspopup="listbox" aria-expanded={open} onClick={toggle}>{label}</button>
<div onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) close(); }}>
```

**Tests Required**：DOM 級——focus 不清空、開合、點選 commit、外點關閉、自由輸入 commit、commit 回顯。

### Convention: 顯示中文、寫入英文（2026-10-01）

**What**：`SUBTYPE_LABELS: Record<string,string>`（`types.ts`）給 subtype 下拉中文標籤；`getSubtypeOptions` 回 `{value,label}[]`（同 `getExtraOptions` 形狀）；未映射值回退顯示原值；commit 永遠送英文 snake，DB 只存英文。

**Why**：主上看不懂英文碼，但 DB／prompt／DISTINCT 全是英文 snake——顯示層翻譯，存儲層不動，兩邊不漂移。

**Example**：
```tsx
// label 取表，未映射回退原值（動態 DISTINCT／自由輸入不斷裂）
label: SUBTYPE_LABELS[v] ?? v
```

**Related**：ACTION extra 中文標籤（`ACTION_EXTRA_DIRECTIONS`）同模式先行。

### Design Decision：開源 combobox 評估（2026-09-30）

- Radix 出局：無 Combobox 原語（Popover＋手寫 input＝bug 照單全收）。
- 備選 React Aria `ComboBox`＋`allowsCustomValue`（鍵盤／焦點開箱）；新複雜原語（dialog／menu／calendar）先評 Aria；既有兩件不遷移（~300 行，零用戶收益）。四慣例對照見任務 research（Tab 透傳／快選自寫／Popover 非模態／testid 保留）。

### Design Decision：雙 combobox 共存（2026-10-01）

**Context**：`SpeakerCombobox`（說話人專用：roster／preview 連動／MISC／無自由輸入）與 `ComboboxInput`（通用：自由輸入、term 域）共享 7 成互動核心卻語義不同。

**Decision**：不硬合併（削足適履）；新需求一律用 `ComboboxInput`；共用核心（抽 hook）等下次動說話人 UI 時順手做，現在重構＝零回報迴歸風險。

---

## Guidelines Index

| Guide | Description | Status |
|-------|-------------|--------|
| [Dialog Review Layout](./dialog-review-layout.md) | 對話審查停靠式佈局：80dvh 根預算、md(768px) 雙欄、滾動所有權、A2UI SSOT（2026-09-25） | Ready |
| [Term Review A2UI](./term-review.a2ui.json) | 術語審查佈局 SSOT：TermReviewRoot/ToolPanel/Grid/ActionPanel/GrepScroller+OccurrenceGrid 雙行（原文行+譯文行）資料契約（2026-09-27） | Ready |

---

## Pre-Development Checklist

> 在 frontend 層寫程式碼前，先確認以下事項：

1. **讀本 index 相關指南**：改動對話審查佈局先讀 `dialog-review-layout.md` 全文（含 A2UI SSOT 與 Wrong vs Correct），改動術語審查先對 `term-review.a2ui.json`（Root/ToolPanel/Grid/ActionPanel/GrepScroller 雙行契約），不要只靠記憶。派工 jsonl 必須列 JSON **本體**，只列本 index 指針不算數（2026-09-30 fix-8 教訓：指針餵了、本體沒餵，照樣先斬後奏）。
2. **確認 A2UI SSOT**：`dialog-review.a2ui.json` / `term-review.a2ui.json` 各為佈局唯一真相；JSX 結構與 CSS 高度必須與其對照一致，不各自定义。
3. **確認斷點語意**：`md(768px)` 起雙欄是為了 iPad 豎屏；任何 `useIsDesktop`-式 JS 斷點 + 抽屉回退必須有 iPad 真機證據，否則禁加。
4. **確認高度權威**：高度/寬度/overflow 只收斂到 `index.css` `.dialog-review-*`（`@media(min-width:768px)` + `@supports(dvh)` 覆蓋）；JSX 只留結構類。
5. **確認 landmark**：CharacterInspector 常駐單實例、`role="region" aria-label="角色檢視"`；禁 `role="dialog"`/`aria-modal` 模態。

## Quality Check

> 程式碼寫完後，依序驗證：

1. **typecheck**：`tsc --noEmit` 全綠（或 `pnpm --dir frontend typecheck`）。
2. **test**：`vitest run` 全綠；含 iPad 停靠測試（單實例 region、無 dialog、聚焦更新同一 inspector）。
3. **build**：`vite build` 全綠。
4. **抽屉殘留掃描**：`useIsDesktop` / `inspectorOpen` / `aria-modal` / `role="dialog"` / `.app-inspector-drawer` / `.app-segment-scroll` 全域零命中。
5. **A2UI 對照**：root/tools/main/feed/inspector 高度與滾動歸屬逐項對 `dialog-review.a2ui.json`；術語側 Root/ToolPanel/Grid/ActionPanel/OccurrenceGrid 雙行契約逐項對 `term-review.a2ui.json`。
6. **真機矩陣**（無法本地驗時明確標記待驗）：768×1024、1024×768、834×1194，無 backdrop，三區獨立滾到底，SaveBar 可見。

---

**Language**: 文件全中文（程式識別符、檔名、命令維持英文）。
