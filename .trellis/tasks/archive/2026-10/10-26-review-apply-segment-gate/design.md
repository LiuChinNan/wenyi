# design.md — 逐段新鮮度閘（segment-based diff）

## 1. 契約變更面

| 檔案 | 變更 |
|---|---|
| `trans_novel/pipeline/review_workflow.py` | `_review_net_changes`：changes append 增 `"base_target": baseline.get(location)`（R1，一行）；docstring 補註 |
| `trans_novel/pipeline/review_apply.py` | `_list_candidates`：刪 ctx-digest viability 檢查（保留 completed/changes 非空）；`_merge_results` 後新增逐段三態篩；summary 增 `stale_skipped`；菜單剔除理由不再含 digest 類 |
| `trans_novel/cli.py` | 菜單 rows 無契約變化（原 exclusion 顯示照走，只是 digest 類不再出現）；成功輸出補 `stale_skipped N`（>0 時） |
| `trans_novel/pipeline/runstore.py` | 無改（`_iter_review_results_newest` 排序 SSOT 沿用；`review_content_digest` 續存供 review 管線/統計） |
| `tests/` | test_review_workflow.py（base_target 寫出）、test_review_apply.py 重寫 viable 相關 11 支 + 新增 AC1-AC3 |

## 2. 逐段三態判定（核心邏輯）

```
merged rows（合併 + --chapter 過濾後）：
for row:
    base = row.get("base_target")            # 新：字符串；舊記錄：走快照鏈重建
    cur  = live segment.target or ""         # 鎖外讀（與現行位置一致）
    if cur == base:                    → pending（可套用）
    elif cur == suggested_target:      → skipped_idempotent += 1
    else:                              → stale_skipped += 1（靜默）
```

- **判定序保留現行實作（冪等先於 base）**：退化記錄 `base == suggested` 時歸
  冪等而非 pending（重寫意義=冪等計數字義；代碼註解已記）。
- **舊記錄（`base_target` 缺失）— 快照鏈重建（2026-10-26 主上裁示「find a way to
  support old format」）**：apply 只 mutate `applied[]` 指到的段且留
  before|after 快照 + finished_at → 對每段 `(ch, i)`：
  1. 與源 review 的 `started_at` 比時序：無任何 apply（finished_at > review
     started_at）的 `applied[]` 含 `(ch, i)` → 該段 target 自審校未變 →
     base = 現值 → pending；
  2. 有 → 取最後一次動過其段的 apply 的 `before/ch<N>.json` 同位置值 = base；
  3. 快照缺失/記錄損壞 → 保守歸 `stale_skipped`（訊息注明原因），fail-soft
     與三態一致。
  新格式 `base_target` 仍是快路徑（直接用，不觸鏈掃描）。
- **座標越界**：維持既有 `ValueError`「請重跑 review」（結構性錯非單段過期）。
- **context digest 降級**：`content_digests.context` 續寫續存，僅供人讀/統計；
  `_merge_results` ctx 互檢刪除（無 viability 意義了）。

## 3. 時序（不變處明示）

```
candidates（menu 全列 completed+changes 非空）
→ select_reviews / --all / --review-id
→ _merge_results（含 --chapter 過濾；無 digest 檢查）
→ 逐段三態篩（pending / idempotent / stale）
→ pending 空 → ValueError（含三態計數）不建目錄
→ 行選單（pending rows；選號可扣 -N）
→ ApplyRunStore 鎖內：STATUS_DONE 前置閘（保留）→ write
```

- **STATUS_DONE 前置閘保留**（章狀態過期與逐段過期是兩回事，鎖內先驗）。

## 4. 決策軌跡

| 決策 | 選擇 | 否的替代 | 為何 |
|---|---|---|---|
| 過期段處置 | 靜默跳過+計數 | 列出禁套 | 主上裁示；工作流最輕 |
| viability | 段級 base diff | 章級 digest map | 段級即正解（主上明裁）；章級也會凍結同章未套段 |
| 旧記錄 | 視為 stale_skipped | 重建 base（re-客觀化失真） | 靜默+計數語義一致 |
| ctx digest | 降級統計參考 | 刪欄 | result.json 契約面不破 |

## 5. 風險

- base_target 增大 result.json 體積（每笔含全文 target 一次）——可接受（千段級
  数 MB 級）；若日後嫌大，SSOT 仍可從 rounds 解出，不需雙存。
- 真書現有 8 條舊記錄（無 base_target）套用即 stale_skipped——AC3 驗i，訊息
  清楚即可。
- 回滾 = git revert（契約僅增欄+閘換判準，無資料遷移）。
