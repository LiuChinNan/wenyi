# Dialog review TERM filter select apply character UI

## Goal

對話審查面板新增 TERM 批量指派：自由文本子串過濾 → 命中多選（部分/全選）→ 角色下拉 → 一鍵應用為 assign dirty，沿用術語 GrepScroller 已驗證形態。

## Requirements

- R1 TERM 過濾：獨立 `BulkAssignBar` 頂部輸入框；語義 = source/target 大小寫不敏感子串（復用 `matchesFilters` search 語義，`frontend/src/hooks/useSpeechReview.ts:83-87`）；空 TERM 時 bulk 區只顯示輸入提示，不列段。（09-20 R7 修訂下條：改 regex always）
- R7 TERM 正則（09-20 用戶定案 regex always，單人用、免開關）：命中 = `new RegExp(term, "i")`（ECMAScript，非 POSIX；`[[:class:]]`/BRE 不支持）對 `source+"\n"+target` 測試；空 TERM 不構造、不列段；非法 pattern 行內報錯（`bulk-regex-error`）、零命中、全選/應用禁用；placeholder 註明正則（如 `正則過濾原文/譯文，如 哈+|（笑）…`）。
- R2 隱藏 + 對照：TERM 非空時默認隱藏非命中段；保留「顯示全文對照」切換（切換回既有高亮不隱藏行為 `frontend/src/components/SegmentFeed.tsx:137-147`）；每個命中附 ±6 段上下文（N-6..N+6，原文+譯文 detail `<details>`，只讀、不可選、不計入命中）。
- R3 選集：命中 dialogue 段逐行 checkbox + 全選/清空（全選 = 過濾命中 dialogue 段，不含整章、不含旁白、不含上下文段）；0 選時應用禁用，計數即時（`共 N 處命中，已選 M`）。
- R4 批量指派：角色下拉（復用 SpeakerCombobox target 顯示 + `(source)` 撞名消歧 `frontend/src/components/SpeakerCombobox.tsx:23-35`）+ 應用按鈕 `應用選集（M，其中已確認 K）`；點擊後對 M 段逐段調既有 `r.addDirty({segment_index, action:"assign", speaker, prev})`（`frontend/src/App.tsx:79-85` 語義），覆寫該段舊草稿；默認覆寫 confirmed，無二次確認；應用後清空選集、保留 TERM。
- R5 作用域守衛：只 dialogue 段（`isDialogue` 三鍵判定 `frontend/src/hooks/useSpeechReview.ts:33-36`）可命中可選；state-free 旁白段無 checkbox、無 mutation（沿 `speech-web.md §3` attribution 契約）；dirty 覆寫與 SaveBar 保存鏈不變（計數+摘要+撤銷+全部保存 `frontend/src/components/SaveBar.tsx:1-95`）。
- R6 409 恢復（09-20 實測 bug：術語面板 fix/nlp-fix-apply 帶 rerender 重寫章節後，dialog revision 過期，保存 409 且無恢復路徑）：stale 時 SaveBar 出「刷新章節（保留草稿）」按鈕；點擊重拉本章（新 revision，清 stale/error），保留全部 dirty 與 bulk 選集；再保存即落盤。
- R8 SKIP 已確認（09-20 用戶追加，默認不勾）：BulkAssignBar 應用鈕旁加「跳過已確認」checkbox（`bulk-skip-confirmed`，默認 unchecked；TERM 切換保留偏好，切章清空）；勾選時應用集 = 選中 − confirmed，文案 `應用選集（M'，跳過 K）`；未勾時沿 R4 文案 `應用選集（M，其中已確認 K）`；有效 M'=0（未選或全被跳過）或無角色時禁用。
- R8b 勾選即隱藏（09-20 用戶糾正）：`skipConfirmed` 勾選時 confirmed 命中段不渲染（N/M/K 全按可見集計；K = 隱藏的 confirmed 命中數）；勾選瞬間把已選中的 confirmed index 移出選集；showFull 全文對照仍顯示全部（逃生口語義不變）。
- R9 SKIP 已指派（09-20 用戶追加，默認不勾）：BulkAssignBar 加「跳過已指派」checkbox（`bulk-skip-assigned`，默認 unchecked；TERM 切換保留偏好，切章清空）；assigned = 有效 speaker 非空（dirty assign 取 op.speaker、dirty narration 取 null、其餘取 `meta.speaker`；空/空白 = 未指派）；勾選時已指派命中段不渲染；N/M 全按可見集；K = 隱藏 confirmed 數（沿 R8b），J = 隱藏已指派數中非 confirmed 部分（K∩J 不重疊）；文案統一 `應用選集（M'，跳過{parts}）`（parts：K>0 → `K確認`、J>0 → `J指派`、`、` 連接；皆零 → `應用選集（M'）`；兩開關全關沿 R4）；勾選瞬間把已選已指派 index 移出選集；showFull 仍顯示全部。

## Acceptance Criteria

- [ ] TERM 輸入得 N 命中，非命中隱藏；切「全文對照」後全文可見且命中高亮。
- [ ] 每命中上下文 ±6 段只讀，不可勾選。
- [ ] 部分勾選/all/清空計數正確；0 選應用禁用。
- [ ] 選角色+應用後 M 段出現 dirty 未保存標記，SaveBar 計數 +=M；confirmed 段被覆寫無彈窗，文案預告 K。
- [ ] 旁白段無 checkbox；既有單段 Combobox、批量確認、marker 導航、 saving/stale 鏈無退化（`pnpm --dir frontend test` + `tsc --noEmit` 綠）。

## Technical Notes

- 狀態全前端易失（沿 `speech-web.md §1`：篩選/草稿禁新增 state 文件）；批量應用不直調 POST，走 dirty → SaveBar 既有 `speaker-batch` 原子鏈。
- `pendingMarkers`（`useSpeechReview.ts:92-99`）不動：marker 仍走待審交集；bulk 選集為獨立 `Set<segment_index>`，與 focusedIndex/inspector 預覽不互斥。
- 決策軌跡：Q1 TERM=自由文本子串（09-20，用戶選 A）；Q2 默認隱藏+全文切換+±6 上下文（09-20）；Q3 全選=命中 dialogue（09-20）；Q4 覆寫 confirmed 無二次確認（09-20）；Q5 獨立 BulkAssignBar 置 SegmentFeed 頂部 marker-bar 下（09-20）。

## Out of Scope

- 後端 API/索引變更、說話人推斷算法、術語面板改動、整章全選。
