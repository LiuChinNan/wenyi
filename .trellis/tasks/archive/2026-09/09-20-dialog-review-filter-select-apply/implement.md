# Implement：Dialog TERM 批量指派

## Checklist（順序執行）

1. 新增 `frontend/src/components/BulkAssignBar.tsx`：TERM input + 計數 + 全選/清空 + 角色 select（target/(source) 消歧）+ 應用按鈕（M/K 文案，0 禁用）+ 全文切換；props：segments/roster/hits/selected/targetSpeaker/showFull + 回調。
2. 新增命中計算 helper（就近放 BulkAssignBar 或 `useSpeechReview.ts` 純函數）：`isDialogue && (source+target).toLowerCase().includes(term)`；上下文取同章 index 前後 ±6（按數組序，非 segment.index 連續性）。
3. `App.tsx` dialog 分支：marker-bar 下掛 BulkAssignBar；維護 `bulkTerm/selected/showFull/targetSpeaker` 本地 state；TERM 切換清空選集；應用時逐段 `handleAssign` 後清空選集。
4. `SegmentFeed.tsx`：bulk 模式（bulkTerm 非空且 !showFull）只渲染 hits + 每卡 `<details>` 上下文；全文模式沿舊高亮；命中卡首行加 checkbox（僅 dialogue）。
5. 補前端測試：命中/隱藏/上下文只讀、全選=命中 dialogue、0 禁用、應用→dirty+=M、旁白無框、撞名下拉值為 source。
6. R6 409 恢復：`useSpeechReview` 加 `refreshChapter()`（重拉本章取新 revision，清 stale/error，保留 dirty 與 bulk 選集）；SaveBar stale 區加「刷新章節（保留草稿）」按鈕（`data-testid="refresh-chapter"`，saving 中禁用）；App 接線；補測試（409→stale→刷新→revision 更新+dirty 保留→再保存成功）。
7. R7 TERM 正則：`bulkHits` 改 `new RegExp(term,"i")` 測 `source+"\n"+target`，空 TERM 不構造；App try/catch 非法 pattern → `bulkRegexError` state，BulkAssignBar 行內報錯（`bulk-regex-error`）、零命中、全選/應用禁用；placeholder 註明正則；補測試（正則命中/`i` 大小寫不敏感/非法報錯禁用/空不構造）。
8. R8 SKIP 已確認：App 加 `bulkSkipConfirmed` state（默認 false；TERM 切換保留，切章清空）；BulkAssignBar 加 checkbox（`bulk-skip-confirmed`）+ 勾選時文案 `應用選集（M'，跳過 K）`、有效 M'=0 禁用；`handleBulkApply` 勾選時過濾掉 confirmed 段；補測試（勾選跳過/全確認+勾選禁用/取消恢復全量）。
9. R8b 勾選即隱藏：App 派生 `visibleHits = skipChecked ? hits.filter(status!=="confirmed") : hits` 傳給 BulkAssignBar/SegmentFeed（N/M/K 全按可見集；K=隱藏 confirmed 命中數）；toggle-on  handler 內把已選 confirmed index 移出選集；SegmentFeed 兩處 `bulkHits` 調用點同步隱藏邏輯（或改由 App 傳入可見集，二選一保持單一真相源）；showFull 仍渲染全部；補測試（勾選 confirmed 行消失/取消重現/計數按可見集）。
10. R9 SKIP 已指派：App 加 `bulkSkipAssigned` state（默認 false；TERM 切換保留，切章清空）；有效 speaker helper（dirty assign→op.speaker、dirty narration→null、餘 `meta.speaker`；空/空白=未指派；與 SegmentFeed 既有 effectiveSpeaker 語義一致，盡量複用/靠近）；visibleHits 再減已指派（與 skipConfirmed 取並集）；K/J 不重疊計法 + 統一 `跳過{parts}` 文案（含 R8 `跳過 K` → `跳過 K確認` 改法，同步改 R8 測試斷言）；toggle-on prune 已選已指派；補測試（勾選隱藏已指派/兩開關並集/文案 parts/取消重現）。
11. 跑 `pnpm --dir frontend test` + `tsc --noEmit`；後端 `uv run pytest tests/test_speech_web.py -q` 保無退化。

## Validation

```bash
pnpm --dir frontend test --run
pnpm --dir frontend exec tsc --noEmit
uv run pytest tests/test_speech_web.py -q
```

## Risky files / Rollback

- `App.tsx:197-232`（掛載點）、`SegmentFeed.tsx:137-147`（渲染分支）——改前 snap；回滾刪 BulkAssignBar 引用即回舊視圖。
- 誤批量應用回滾：SaveBar 撤銷（dirty 未保存前零後端影響）。

## Review gates

- `trellis-check`：spec（speech-web §3 attribution/§8 下拉全名）+ prd/design 對齊 + 上述三命令綠。
- 用戶 review 後才 `task.py start`。
