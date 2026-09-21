# Implement：分階段落地（grid-first）

> 只列可驗證步驟；prompt 模板不寫單元測試（靠既有迴歸測試守衛）。
> 確定性邏輯（排序、計數不變量、key 規則）照常寫測試。

## Phase 1：Grid vertical slice（先做）

- [ ] 1. Workbench 殼：工具條（搜尋/篩選/排序/計數/save）+ 30vh `EditableTermGrid` + 保留舊 Action 語義。
- [ ] 2. 行身份：key/selection/dirty/scroll 一律 `source`；排序只重排派生 rows。
- [ ] 3. 有效行派生：`serverRow + dirty[source]` 一次計算；失焦合併 dirty；保存仍批量經工具條。
- [ ] 4. 驗證：1000 行真實集連改 20 條 → 三種排序 → 定位草稿 → 保存；source/dirty/revision 正確。
- [ ] 5. 量測：首次渲染、滾動、連續輸入延遲；記閾值，超標才進虛擬化分支。

## Phase 2：OccurrenceGrid（後做）

- [ ] 1. 27vh HV 表：選擇框、`ch:seg:occ`、source text、target（`—` 佔位）、狀態/結果。
- [ ] 2. 表頭 checkbox + indeterminate + 全選（n）/取消全選/應用（n）；不變量 `selected.size ≤ visibleRows.length`。
- [ ] 3. 切 source 清空選集；應用成功清空；`mutationBlocked` 禁用寫按鈕；409 → `markStale`。
- [ ] 4. 後端擴展 `target`/`target_snippet` 後才點亮譯文列（另開契約任務）。

## Phase 3：佈局收口（最後）

- [ ] 1. refine 獨立 pane（語義不變）；窄高切 action tabs。
- [ ] 2. 移除 TermFocus 主入口（保留組件或標 LEGACY，另議）。
- [ ] 3. 全量迴歸：`pnpm vitest run` + 手測鍵盤/焦點/409 路徑。

## 驗證命令

```bash
pnpm --dir frontend vitest run
pnpm --dir frontend exec tsc --noEmit
```

## 回滾點

- 任一 Phase 驗收失敗 → 停下一 Phase；Grid 問題先回 TermFocus 入口，不帶病疊加 Occurrence 改動。
- 虛擬化若破壞輸入焦點/source 身份 → 縮回分頁/窗口化，不上線錯誤行編輯。
