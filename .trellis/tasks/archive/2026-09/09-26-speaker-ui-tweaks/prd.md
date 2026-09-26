# 角色審校UI三項優化

## Goal

對話審查面板三處鍵盤/焦點體驗優化：建議區跳過 Tab、角色下拉數字前綴快選、保存後焦點不丟。

## Requirements

### R1 建議相關區跳過 Tab（仍可滑鼠/觸控點擊）
- 範圍（Q1=B）：`RuleSuggestion` 卡片內互動元素 + `SpeakerCombobox` 打開時的搜尋 input，不進入 Tab 順序。
- 行為：`Tab` 鍵只在段間 combobox 按鈕（待審段）與 marker 導航/保存欄之間移動；打開下拉後搜尋框 `autoFocus` 行為保留（滑鼠點開後可直接打字），但 Tab 不主動停留建議區按鈕。
- 約束：僅改 `tabIndex`/焦點屬性，不改點擊/觸控行為；旁白段 combobox 保持 `tabIndex=-1`。

### R2 角色下拉數字前綴快選（1-9）
- 所有角色下拉（`SpeakerCombobox` 行內 + `BulkAssignBar` 目標角色下拉，一致）選項顯示 `1. 名前` 前綴，從 1 開始。
- 快選：下拉打開時按 `1-9` 直接確認對應候選（免 Enter），關閉下拉；與現有 `ArrowUp/Down + Enter`、`Escape`、`mouseDown` 行為共存。
- 編號基準：當前過濾後可見列表順序（搜尋過濾後重編 1..N）；超過 9 的候選無數字快選，仍可用方向鍵/滑鼠。
- 前綴僅顯示層（寫入值仍為 source），撞名消歧 `(source)` 保留。

### R3 保存後焦點保持（同段回焦，覆蓋所有 save 路徑）
- 範圍：SaveBar「全部保存」+ 批量指派 `handleBulkApply`（Q3：all save related + bulk apply）。
- 行為：保存/批量應用完成後，焦點回到操作前 `focusedIndex` 所在段的 combobox（`speaker-combo-{seg}`）；若該段已不在渲染集（如 bulk 隱藏模式）則回退到「下一待審」marker，不拋錯。
- 約束：`saveAll` 重拉章節（新 revision）後執行回焦；stale/409 路徑不回焦（保留草稿+刷新按鈕優先）。

## Acceptance Criteria

- [ ] Tab 從段 combobox 按下後不進入建議「套用」按鈕與下拉搜尋框（僅方向鍵/滑鼠可達），滑鼠/觸控點擊仍有效。
- [ ] 下拉打開顯示 `1. …` 起始編號；按 `3` 直接指派第 3 候選並關閉；`1-9` 外按鍵行為不變；搜尋過濾後編號重排。
- [ ] BulkAssignBar 目標下拉同樣有數字前綴與快選。
- [ ] SaveBar 保存成功後焦點仍在原段 combobox；bulk apply 後同樣回焦；無 focusedIndex 時不報錯。
- [ ] `tsc --noEmit` + `vitest run` 全綠；iPad 相關既有測試不回歸。

## Notes

- 輕量任務，PRD-only；實作前讀 `.trellis/spec/frontend/index.md` + `dialog-review-layout.md`（高度/landmark 不動，僅改焦點/選單行為）。
- 不新增 prompt 單元測試（調度硬約束）；確定性邏輯（編號、前綴）沿既有測試守衛。
