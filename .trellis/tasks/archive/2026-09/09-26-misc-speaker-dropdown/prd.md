# MISC speaker dropdown for dialog review WebUI

## Goal

對話說話人審校 WebUI 所有角色下拉加預設 `MISC`（雜角：出現一兩次的零散角色集合），與旁白互斥，僅手動指派。

## Requirements

- 範圍：行內 `SpeakerCombobox` + Bulk 目標下拉（共用元件）+ `FilterBar` 說話人篩選。全加；`RuleSuggestion`/`CharacterInspector` 不動。
- 形態：方案 A——前端虛擬選項 + 後端放行特例。不寫 roster，不遷移存量，僅未來手動用。
- 值語義：`value="MISC"`，對話 assign（`conf=1.0 status=confirmed`），與 `narration` action 互斥。
- 空不是 MISC：`emptyLabel` 維持「未定」；MISC 為顯式獨立選項，置尾，常駐（roster 空也顯示），搜尋可命中（輸入 MISC 過濾到它）。
- 不做 REGEX speaker classifier：不動 `voice_classifier/dialog_attribution`，MISC 永不自動建議（suggested/weak/ambiguous/none 皆不產出 MISC）。
- 後端：`apply_speaker_batch` assign + confirm 接受 `MISC`（現 `speech_web.py:428` 擋掉）；其餘校驗不變。

## Acceptance Criteria

- [ ] 行內下拉含 MISC，鍵盤 1-9/搜尋/滑鼠皆可確認為 MISC，寫入 `speaker=MISC`
- [ ] Bulk 目標下拉含 MISC，可批量指派
- [ ] Filter 說話人篩選含 MISC，選後命中 `speaker=MISC` 段
- [ ] 後端 assign/confirm `MISC` 成功（revision 原子寫），409/stale 語義不變
- [ ] 自動建議永不產出 MISC；旁白標記不受影響
- [ ] `tsc --noEmit` + `vitest run` + `ruff` + 相關 `pytest` 全綠

## Notes

- label 由實作定（建議 `MISC（雜角）`），value 恆 `MISC`。
- 不做存量遷移、不做提示詞測試（調度硬約束）。
