# implement.md — review-apply 交互增强執行計劃

## 執行順序

1. **service：candidates + merge**（review_apply.py）
   - `_list_candidates(store)`：倒序遍歷 `_iter_review_results_newest`，
     completed 檢查 `changes` 非空與 `ctx digest` 相等當前正文；回
     `(viable[], excluded[{name, reason}])`。
   - `_merge_results(candidates, chapter)`：stamp 升序遍歷並集 + newer-win；
     reasons join；回 merged rows 預備資料。
   - `run()` 簽名增 `select_reviews`；交互次序：candidates → review 層選單
     （r=取消 → CLI 收到空集 → 零寫入零目錄，CLI 打印已取消 exit 0）。
2. **service：rows enrichment**：`source`（eff 全文）、`reasons[]`
   （≤3 + 等N、缺 key 安靜跳過）、`source_ids`。
3. **CLI**：`--all` 改語義 = 全部 viable 合併；`--review-id`/`--all` 互斥；
   review 菜單 `_select_reviews()`（Text 渲染 + parse_selection 復用；
   越界值忽略）；行選單顯示 R6 四要素。
4. **測試**（test_review_apply.py）
   - AC1 菜單 + 合併選號 / AC2 newer-win + folded_count /
     AC3 ctx 不一致整批拒 / AC4 空合併 early exit / AC5 行顯示四要素與
     缺 key 容錯 / AC6 互斥校驗與非"最新"路徑 / `r` 零目錄。
   - 現存 23 tests 必須全綠（重命名/簽名調整處同步改）。
5. **驗證命令**：`uv run pytest tests/test_review_apply.py -q`；
   `uv run pytest tests/ -q`（全量，僅既有 smoke 環境失敗可接受）；
   `uv run ruff check trans_novel/ tests/`。
6. **真書演練（parent 自己跑）**：實書合併入口（AC8）。

## 風險檔 / 回滾

- `review_apply.py` 簽名變化 → cla 兩處 CLI 呼叫同步；e9aacff 測試契約
  （result.json 欄位、事件名）不得回歸。
- 回滾 = git revert 單 commit。

## start 前檢查

- [x] implement.jsonl / check.jsonl 生條目已備
- [ ] 主上批准本摘要 → task.py start
