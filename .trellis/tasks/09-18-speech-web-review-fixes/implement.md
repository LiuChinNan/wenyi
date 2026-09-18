# 執行計畫：speech web 審校 UX 五項修復

## 有序清單

1. `types.ts`：`ChapterSummary += unconfirmed_count: number`（相容舊資料可選 `?` + 渲染端 `?? 0`）。
2. `App.tsx`：
   - option 標籤 `` `${c.title} (待審 ${c.unconfirmed_count ?? 0})` ``；
   - 新增 `handleConfirm(segIndex)` 生成 `confirm` dirty；
   - `saveAll` 成功後重拉 book（`fetchBook`）更新下拉數（靜默失敗）。
   - `useSpeechReview` 需暴露重拉 book（`refreshBook`）或在 App 層直調 `fetchBook`。
3. `SegmentFeed.tsx`：
   - 卡片 `onClick` 只對 `isDialogue` 調 `onFocus`；
   - `details/summary` 加 `tabIndex={-1}`，summary click `stopPropagation`；
   - 性別配色：`effectiveSpeaker` + `normalizeGender` + 四態 class（篩選 `hit` 高亮優先）；
   - 對話操作列：未確認段 render V（`confirm-{i}`）+ X（沿用 `narration-{i}`，文字 `✕` + tooltip/aria `標為旁白`）；已確認段無 V/X；
   - combo 傳 `tabbable={isPending(seg)}`。
4. `SpeakerCombobox.tsx`：button 加 `tabbable` prop → `tabIndex`。
5. `App.test.tsx`：mock chapters 補 `unconfirmed_count`；新增用例：
   - 下拉顯示 `第一章 (待審 N)`（含 0 章）；
   - 旁白點擊不改 marker 按鈕狀態；
   - V/X 存在性、V 空 speaker disabled、X 產生 narration dirty；
   - 性別四態 class（至少男未確認/女已確認兩態 + unknown 中性）；
   - confirmed combo `tabindex="-1"`。
6. 全量驗證（見下）。

## 驗證命令

```bash
cd frontend && npm test -- --run   # 或 npx vitest run（以 package.json 為準）
uv run ruff check trans_novel/speech_web.py frontend 2>/dev/null || true  # 後端零改動，僅確認
uv run pytest tests/test_speech_web.py -q
```

## 風險檔 / 回滾點

- `frontend/src/components/SegmentFeed.tsx`（改動最集中）——回滾：`git diff frontend/src > /tmp/speech-fix.patch` 先存檔再改。
- `frontend/src/App.tsx`（下拉 + handleConfirm + 重拉 book）。
- `frontend/src/App.test.tsx`（fixture 改動影響全部用例——先補欄位再跑全綠）。

## Review gates

- `task.py start` 前：prd/design/implement 三件 + jsonl 雙檔已評審（本階段出口）。
- 實作後：`trellis-check` 全範圍（含跨層：後端 payload ↔ `types.ts` 對齊）。
