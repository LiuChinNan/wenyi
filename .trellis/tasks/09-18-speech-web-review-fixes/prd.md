# speech web 審校 UX 五項修復

## Goal

`uv run trans-novel speech web` 前端五項審校 UX 缺陷修復：章節待審數可見、Tab 只走未確認對話、未確認段右下角 V/X 快捷鍵、性別配色（已確認/未確認區分）、旁白段不劫持 marker 導航焦點。

## Background（已確認事實）

- 後端 `trans_novel/speech_web.py:80-105 build_book_payload` 已回 `unconfirmed_count`（`auto+unresolved`），前端未使用。
- 前端 `frontend/src/types.ts:3-7 ChapterSummary` 無 `unconfirmed_count` 欄位；`frontend/src/App.tsx:78-89` 章節 `<select>` 只 render `c.title`。
- `frontend/src/components/SegmentFeed.tsx:118-130` 每段卡片 `div onClick(() => onFocus(seg.index))`，含旁白段；`134-137 details/summary 日文原文` 可聚焦；`139-178` 對話塊只有 combobox + 文字「標為旁白」按鈕（`166-176`），無 V/X。
- `status chip`（`148-158`）只有 confirmed 綠 / 其他灰，無性別色。
- marker 導航（`54-65`）：`markers.indexOf(focusedIndex)`，旁白段 index 不在 markers 內 → `-1` → prev/next 全 null → disabled。根因即第 5 項。
- fixture `frontend/src/App.test.tsx:9-17` mock book chapters 無 `unconfirmed_count`；gender 用 `男/女`（與用戶說的 `male/female/unknown` 不一致，需相容兩者）。

## Requirements

### R1 章節下拉顯示待審數（單選）
- 格式：`標題 (待審 N)`，`N=0` 照樣顯示 `標題 (待審 0)`。
- `N` = 該章 `auto + unresolved` 段數（含本地 dirty 未存前以後端值為準，存檔重拉後更新）。
- 單選 `<select>` 不變。

### R2 Tab 只走未確認對話的 speaker dropdown
- Tab 順序只含 `status auto/unresolved` 對話段的 `speaker-combo-{i}`；`confirmed/mixed` 對話段 combo 以 `tabIndex=-1` 跳過 Tab（滑鼠點擊仍可用；marker 導航 `.focus()` 仍可程式聚焦）。
- `details/summary 日文原文` 全 `tabIndex=-1` 不可聚焦（展開/收合改由滑鼠點擊 summary 文字；鍵盤用戶不依賴它）。
- Shift+Tab 倒走行為不變；Enter 開 dropdown 後方向鍵/Enter 確認行為不變。

### R3 未確認對話段右下角 V / X icon 按鈕
- V = confirm 當前預測 speaker（同單段 `confirm`，走 `onConfirm`→ 本地 dirty；speaker 為空/空白時 disabled + tooltip 說明）。
- X = 標為旁白（取代現有文字「標為旁白」按鈕，`testid narration-{i}` 保留，tooltip `標為旁白`）。
- 只在未確認（auto/unresolved）對話段顯示；已確認段不顯示。
- 位置：對話卡片右下角（卡片 `relative` + 按鈕組 `absolute right-2 bottom-2` 或等效 flex 右下）。

### R4 性別 fg/bg 配色，已確認/未確認區分
- gender 值域相容：`male/男/m` → 男；`female/女/f` → 女；其餘（含空）→ unknown 中性（維持現有樣式）。
- 配色（orchestrator 定版，用戶已接受）：
  - 男已確認：bg `#DBEAFE` + 譯文 fg `#1E40AF` + 實線邊；
  - 男未確認：bg `#EFF6FF` + fg `#1E40AF` + 虛線邊；
  - 女已確認：bg `#FCE7F3` + fg `#9D174D` + 實線邊；
  - 女未確認：bg `#FDF2F8` + fg `#9D174D` + 虛線邊。
- 上色範圍：整段對話卡片 bg + 譯文 fg；旁白段不上色。
- 有效 speaker 取 dirty 覆寫優先（有該段 assign/confirn dirty 取其 speaker，否則取 `meta.speaker`）；dirty 標旁白視為旁白不上色。
- 無深色模式/色盲對比要求。

### R5 旁白段不劫持焦點，marker 按鈕永遠可用
- 點擊旁白段（非對話段）不改 `focusedIndex`（保留上個值）；篩選啟用時同邏輯。
- `日文原文` 展開不算聚焦（不調 `onFocus`）。
- 對話段點擊聚焦行為不變。

## Acceptance Criteria

- [ ] R1：下拉選項文字為 `第一章 (待審 2)` 格式；0 顯示 `(待審 0)`；切章單選不變。
- [ ] R2：全章 Tab 遍歷只停 `auto/unresolved` 段 combo；confirmed 段 combo Tab 跳過但滑鼠可點；`日文原文` summary Tab 跳過。
- [ ] R3：未確認對話段右下角有 V（預測為空時 disabled）與 X（tooltip `標為旁白`）；V 點後產生 confirm dirty；X 點後產生 narration dirty；已確認段無 V/X。
- [ ] R4：男/女 × 已確認/未確認四態卡片 bg/fg/邊線符合 §R4 色板；unknown 維持現有樣式；dirty assign 即時換色。
- [ ] R5：點旁白段後 `marker-prev/next` 不 disabled（`focusedIndex` 不變）；篩選啟用同效；展開日文原文不影響 marker 位置顯示。
- [ ] `frontend` 既有 vitest 全綠（含 fixture 補 `unconfirmed_count` 與新行為測試）。
- [ ] 後端零改動（`speech_web.py` API 形狀不變）。

## Out of Scope

- 多選章節、批量跨章操作。
- 深色模式、色盲高對比、SVG 圖庫引入（V/X 用文字字元 + tooltip）。
- 後端計數定義變更、revision/寫入契約變更。
- prompt 模板單元測試（調度硬約束禁止）。

## Open Questions

- 無（blocking 問題已在 09-18 問答中收斂）。
