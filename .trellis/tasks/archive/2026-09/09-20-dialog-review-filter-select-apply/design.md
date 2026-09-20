# Design：Dialog TERM 批量指派

## 第一性原理（一句話）

用戶要把「含同一子串的多個對話段」一次性歸給同一說話人；最小機制 = 子串過濾出集合 → 集合選子集 → 子集寫同一 speaker。

## geju 格局判斷（thesis）

- Thesis：對話面板缺的不是 filter，而是 GrepScroller 已證明的 select-apply 閉環；把術語面板的閉環搬到對話面板，TERM 只是該閉環的第一個過濾器。
- Trap：既有只高亮不隱藏 + 單段 Combobox 是單點審查最優，批量時反成誤選源；守舊會把 bulk 硬塞進 FilterBar。
- Direction：新增獨立 `BulkAssignBar`（過濾+選集+指派三合一操作條），SegmentFeed 在 bulk 模式切聚焦渲染；FilterBar 既有語義零動。
- Kill：不做術語聯動下拉、不做整章全選、不做二次確認彈窗、不動 `pendingMarkers`。
- Falsifier：若真實章節 TERM 命中>200 且用戶仍要逐段看上下文，則 ±6 上下文需改虛擬列表。

## goudi 落地（最小可驗證）

- Verdict：go（縮小到前端純展示+dirty 複用，無後端）。
- 首個 proof：`BulkAssignBar` 空態→輸入 TERM→N 命中→勾 M→選角色→應用→SaveBar +=M，全程不碰後端。
- 止損：應用走既有 dirty，錯選即 SaveBar 撤銷；全文切換即回退舊視圖。

## 最佳實踐研究（filter+hide+select+dropdown+apply）

| 來源 | 形態 | 借用 |
|---|---|---|
| GrepScroller `GrepScroller.tsx:99-142` | `共 N 處命中，勾選後應用` + 複選列表 + `應用選集（M）`（0 禁用）+ 結果計數 + 應用後清空選集 | 文案/計數/禁用/清空全抄 |
| GlossaryGrid `GlossaryGrid.tsx:59-97` | filter bar 獨立一列，grid 行獨立 | Bulk 條獨立，不塞 FilterBar |
| Gmail/GitHub bulk | 全選=當前過濾集合；上下文只讀 | 全選=命中 dialogue；±6 上下文不可選 |
| 對抗審查結論 | 隱藏省聚焦但丟對照；覆寫省步但傷定稿；下拉撞名誤指派 | 全文切換+按鈕預告 K+target(source) 消歧，三處對沖 |

## UI 結構（BulkAssignBar 置 SegmentFeed 頂部 marker-bar 下）

```
[TERM 輸入] [共 N 處命中，已選 M] [全選][清空] [角色下拉] [應用選集（M，其中已確認 K）] [顯示全文對照 ☐]
命中卡：[☑] 段i 原文/譯文 + combobox 現狀 + status/conf + dirty 標
        └ <details> 前後 ±6 段（原文+譯文，只讀）</details>
```

- 控件：input(search TERM) + button(全選/清空/應用) + select(角色，下拉沿 SpeakerCombobox label 規則) + checkbox(全文對照) + checkbox(逐行)。
- 空態：`輸入 TERM 聚焦待批量指派的對話段。`；TERM 無命中：`無匹配對話段。`
- data-testid：`bulk-term, bulk-count, bulk-select-all, bulk-clear, bulk-speaker, bulk-apply, bulk-show-full, bulk-row-{i}, bulk-check-{i}`。

## 數據流/契約

- 純前端派生：`hits = segments.filter(isDialogue && substring(TERM))`；`selected: Set<index>`；`targetSpeaker: source|null`；`K = hits∩selected∩(status==confirmed).length`。
- 應用：`for i in selected: onBulkAssign(i, speaker)` → `App.handleAssign` 同語義（`assign + conf=1.0 + confirmed` 經後端既有鏈）；`setSelected(clear)`。
- 不變：`matchesFilters/pendingMarkers` 不動；`roster` 身份恆 canonical source；state-free 段永無 checkbox。

## 兼容/回滾

- 既有 FilterBar/search/marker/V/X/性別色零改；TERM 空時 SegmentFeed 原樣渲染。
- 回滾：刪 BulkAssignBar 引用即回舊 UI；dirty 誤應用經 SaveBar 撤銷。
