# design.md — review-apply 来源选择/合并 + 行显示

## 1. 模块边界（全部改动限于既有 lane 面，不新增檔）

| 檔案 | 變更 |
|---|---|
| `trans_novel/pipeline/review_apply.py` | `ReviewApplyService` 增加：`_list_candidates(store)`（viable 枚举+排除）、`_merge_results(candidates)`（changes 并 + newer-win 折叠 + ctx 互检）、rows 增 `source`/`reasons[]`；`run()` 增加 `select_reviews: SelectorFn | None` 回呼（review 层選單由 CLI 持有 console/stdin；service 只做資料與閘） |
| `trans_novel/cli.py`（review_apply 命令） | 兩層交互：review 菜單回呼 `_select_reviews()`（行=`[n] review-<stamp> scope termination 問題K 建議M`，經 Text 渲染防注入的 review id 原樣白名單校驗）＋行選顯示升級（R6）；`--all` 語義改為合併；`--review-id`/`--all` 互斥校驗 |
| `trans_novel/pipeline/runstore.py` | 無改（`_iter_review_results_newest` 排序 SSOT 復用）；`runstore.review_content_digest` 復用 |
| 測試 | `tests/test_review_apply.py` 擴：candidates/merge/menu/rows/reasons/superseded |

## 2. 資料流

```
CLI
  ├─ --review-id X → _load_review(單源) ───────┐
  ├─ --all → _list_candidates(全部 viable) ────┤
  └─ else → _list_candidates → CLI 菜單        │
           select_reviews(rows_subset_ids) ↘   │
       _merge_results(selected)                │
         ├─ ctx digest 互檢（不一致 → ValueError 整批拒）
         ├─ changes 並集；同位 suggested 衝突 → newer 蓋 older（stamp 遞增序）
         ├─ per-row reasons[]：join 各源 issues by issue_key
       rows enrichment（source=segment.eff；舊值 current；provenance=源 ids）
  └─ 行選單（e9aacff 語法 + 新顯示）→ pending → ApplyRunStore 鎖內寫盤
```

- **viable 判定**：`status=completed` 且 `review_content_digest(load_all) == result.content_digests.context`。排除清單（name+reason：running/failed/digest-mismatch/changes-empty）僅在**菜單 mode**顯示提示；`--all` 的 viable 空集 → `ValueError` 列全部排除原因。
- **ctx 互檢**：selected 各自 ctx 必須兩兩相等（等價於全等於當前 digest，因為全為 viable）——防 counts 極端競態在一請求內容變化後 partial。
- **merge 折疊**：按 stamp 升序遍歷每源 changes，`dict[(ch,idx)] = row`（後寫覆蓋）；被覆蓋計 `superseded_count`；同 suggested 不計 superseded（variants 折疊計 `folded_count` 計入 summary）。
- **provenance**：row 帶 `source_ids: [review-stamp...]`（衝突行只有 winner 的 id；顯示 `來自 review-<stamp>`）。
- **reasons join 範圍**：僅 join **被選** review 的 issues；一 row 的 reasons 可能來自多源（同位同值不同 review 各自理由合併展示，最多 3 條，其餘 `…等N條`）。

## 3. CLI 顯示格式（R6 實體）

```
[3] ch2 seg92 來自 review-20261026-003017（mistranslation×1）
    原文：以上、新連載が始まります！
    舊譯：以上，新連載開始了！
    新譯：就這樣，新連載開始了！
    理由：原文「以上」是收束語而非驚嘆……；建議：「就這樣……」
```

- 全部內容欄位走 `Rich Text`（`head.append(..., style=...)`），與現 `_select` P2-9 同法。
- 行數大時（真書 131 源）顯示不分頁：沿用 nlp fix 先例（用戶逐行讀完選號）。
- 菜單與行選共用 `sys.stdin.readline()`；review 層空輸入=`r`（取消），
  行層空輸入=全拒（現契約）。

## 4. 交互狀態機（key設計）

```
run(input, review_id?, chapter?, apply_all, select_reviews?, select?)
  candidates = _list_candidates()          # 閘在源層；FAIL-LOUD
  if review_id: sources=[單源]
  elif apply_all: sources=candidates.viable
  else: sources=select_reviews(candidates)   # CLI 菜單；r→取消（raise CancelledError?）
```

- 取消路徑：CLI 層捕獲「零選」回傳空 set → service 視為取消 → **不建 ApplyRunStore、
  不寫任何檔**，CLI 打印已取消，退出 0（`r` 不是錯誤）。
- `--chapter N` 仍作為過濾器作用於合併後 changes（service 既有 `_select_changes(chapter=)` 挪至 merge 後）。

## 5. 決策軌跡

| 決策 | 選擇 | 否的替代 | 為什麼 |
|---|---|---|---|
| 默认来源 | 菜單多選（含 a=合併） | 只取最新（现状）| 主上明裁「NO last only」 |
| 合併衝突 | newer-win 自動 | 人工逐衝突調停 | 為 UX 最少量；superseded 明示可追 |
| viable 規則 | digest 相等才算 | 菜單全列、選後才閘 | 提前炸比事後炸好；菜單即真相 |
| 折疊衝突-同值 | 靜默折疊+folded_count | 重複列行 | 免重複閱讀 |
| reasons 上限 | 羅列≤3 + 等N | 全羅列 | 顯示密度可控 |

## 6. 風險

- 合併入味語義錯 → stop rule：真書演練發現同位衝突 >10% rows 即停回 PRD。
- 兩層交互打斷腳本化：`--all`/`--review-id` 兩條全非交互路徑保留（R3）。
- 往回滾：本 task 不動 chapter 寫入機制（鎖內 save_chapter 沿用 e9aacff），回滾 = git revert。
