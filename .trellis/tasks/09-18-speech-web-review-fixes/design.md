# 設計：speech web 審校 UX 五項修復

## 邊界

- 純前端改動：`frontend/src/types.ts`、`App.tsx`、`components/SegmentFeed.tsx`、`components/SpeakerCombobox.tsx`（視需要極小改動）、`App.test.tsx` fixture + 新用例。
- 後端零改動：`trans_novel/speech_web.py` `build_book_payload` 已回 `unconfirmed_count`（`speech_web.py:80-105`），`types.ts` 補欄位對齊即可。
- 不碰 API 契約、revision、寫入路徑、prompt 模板。

## 資料流與契約

### C1 章節摘要
- `ChapterSummary += unconfirmed_count: number`（可選相容舊 fixture：`?? 0`）。
- `App.tsx:84-88` option 標籤：`` `${c.title} (待審 ${c.unconfirmed_count ?? 0})` ``。
- 計數 SSOT = 後端；本地 dirty 不重算下拉數（存檔 `fetchChapter` 重拉後 `fetchBook`？現 `saveAll` 只重拉 chapter。下拉數更新需重拉 book 或樂觀更新——選：save 成功後順手 `fetchBook` 重拉 chapters，失敗靜默保留舊數）。

### C2 有效 speaker 與性別正規化
- `effectiveSpeaker(seg, dirty)`：該段 dirty（`assign` 取 `op.speaker`；`confirm` 取 `seg.meta.speaker`；`narration` 取 null）優先，否則 `seg.meta.speaker`。
- `normalizeGender(g)`：`male/男/m/man/boy` → male；`female/女/f/woman/girl` → female；餘 → unknown。大小寫不敏感、去空白。
- `genderOf(speaker, roster)`：`roster.find(c => c.source === speaker)?.gender` → normalize。
- 四態樣式表（bg/fg/border）：
  - male+confirmed：`bg-[#DBEAFE] text-[#1E40AF] border-solid`
  - male+pending：`bg-[#EFF6FF] text-[#1E40AF] border-dashed`
  - female+confirmed：`bg-[#FCE7F3] text-[#9D174D] border-solid`
  - female+pending：`bg-[#FDF2F8] text-[#9D174D] border-dashed`
  - unknown：現有 `border-ink/15 bg-white`。
- pending 定義沿用 `isPending`（auto/unresolved）。dirty narration 視為旁白不上色（卡片仍 render 對話塊？現 dirty narration 本地不改 `segments` 只記 dirty——卡片仍顯示對話態 + 未保存標記；配色取 dirty speaker=null → unknown 中性，接受）。
- 譯文 fg：`<p>` 加性別 fg class；卡片 bg 換性別 bg（`hit` 高亮 `border-accent bg-accent-soft` 優先於性別 bg——篩選命中仍用 accent 高亮）。

### C3 焦點/TT 契約
- `SegmentFeed` 卡片 `onClick`：僅 `isDialogue(seg)` 才 `onFocus(seg.index)`；旁白段點擊不調。
- `details/summary`：`tabIndex={-1}`（summary + details），且 summary `onClick e.stopPropagation()` 防冒泡觸發卡片聚焦（旁白本就不聚焦；對話段點譯文聚焦、點原文不聚焦——取：summary 點擊不聚焦）。
- `SpeakerCombobox` button：新增 `tabbable: boolean` prop（預設 true）；`SegmentFeed` 傳 `isPending(seg)`。`tabIndex={tabbable ? 0 : -1}`。程式 `.focus()`（`segRefs` effect）不受 `tabIndex=-1` 影響，marker 導航仍能聚焦 confirmed 段（用戶只要求 Tab 跳過）。
- marker 導航邏輯不改（`54-65`）——修輸入端（焦點不再被旁白污染）即根治。

### C4 V/X 按鈕
- 位置：對話操作列改 `relative` 卡片右下：V/X 置 `ml-auto` 群組最右（沿用現 `ml-auto` 的標旁白位置），取代文字按鈕。
- V：`testid confirm-{i}`，`title="套用自動偵測"`，click → `onConfirm(currentSpeaker)`（即 App `handleAssign`？不——V 語義 confirm 預測：走新增 `onConfirmPredict(segIndex)` → App 生成 `confirm` dirty（`buildBatchConfirmOps` 單段版）。speaker 空時 `disabled` + `title="無預測說話人"`。
  - 簡化選項：V 直接複用 `onAssign(seg.index, speaker)`（assign 語義）？不——用戶明確 V=confirm。App 新增 `handleConfirm(segIndex)` 生成 `{action:"confirm"}` dirty。
- X：沿用 `testid narration-{i}`（既有測試 `narration-1` 不破），文字改 `✕` + `title="標為旁白"` + `aria-label="標為旁白"`。
- 只 render 於 `isPending(seg)` 對話段。

## 相容與遷移

- 既有測試：mock book chapters 補 `unconfirmed_count`；`narration-1` testid 保留故切章/保存用例不破；新增用例覆蓋 R1-R5。
- 無狀態遷移、無後端遷移、無路由變更。

## 權衡

- 下拉數 save 後重拉 book 多一次 GET——換計數即時正確；失敗靜默可接受（草稿已清、數下次切章 tự 更新）。
- gender 同時相容中文 `男/女`（現 fixture）與英文 `male/female`（用戶口徑）——多一正規化函數，換未來 roster 口徑漂移不破。
- summary `tabIndex=-1` 讓鍵盤用戶無法展開原文——接受（用戶明確鍵盤只走未確認 combo；滑鼠仍可展開）。

## 回滾

- 純前端未提交變更：`git checkout -- frontend/src` 即回滾；已存檔 task 回滾點見 `implement.md`。
