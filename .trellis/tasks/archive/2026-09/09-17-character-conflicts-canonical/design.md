# Design：character conflicts 回 canonical.json

## 決策（09-17 用戶定案）

- 範圍 **A 全量搬**：改寫路徑 + 存量去重 + 刪 `analysis` 鍵。
- 寫入序：**先 `save_canonical`、後 `save_analysis`，失敗靠重放收斂**（digest 門控保證重跑冪等）。

## 邊界與契約

- 新 SSOT：角色 vote 衝突唯一落點 `canonical.json["conflicts"]`；`analysis.json` 不再含 `character_conflicts` 鍵（`in` 檢查即無）。
- 去重鍵：`(canonical, key)` 二元組（與現 F1 語義一致，`understanding.py:1549-1554`）。`values/resolved/reason` 以新 merge 輪為準覆寫。
- orphan 行（經 `find_character_master` remap 失敗）丟棄 + `log_event("conflict_orphan_dropped")`（沿用現 `:1535-1541` 語義）。
- 寫入序論證：兩 `save_*` 各自原子（`runstore.py:445-447,710-712`，底層 `write_json_atomic`），但跨文件非原子。先寫 canonical：
  - 崩在兩寫之間 → canonical 新、analysis 舊 → 下輪 digest 比對（analysis 內舊 digest）命中失敗 → 重跑 merge → 同 conflicts 重算 → 按去重鍵收斂，無限增生。[COMPUTED]
  - 反序（先 analysis）則崩潰後 digest 已新、conflicts 遺失——靜默丟審計，故反序不可接受。

## 數據流（`_finalize_bible` 內，`understanding.py:1515-1593` 改寫段）

1. 現 R10 remap + F1 剪枝邏輯原樣保留，操作對象由 `analysis["character_conflicts"]` 改為局部變量 `role_conflicts`（來源：本輪 `all_conflicts` + 下述遷移）。
2. 遷移（一次性，幂等）：若 `analysis` 含 `character_conflicts` → 併入 `role_conflicts` 去重 → `del analysis["character_conflicts"]`。`canonical["conflicts"]` 遺留角色行同鍵去重併入（術語行不動——按 `key` 是否屬角色 vote 欄位區分？見風險 R2）。
3. `canonical["conflicts"] = dedup(舊術語行 + role_conflicts)` → `store.save_canonical(canonical)`。
4. `analysis`（已刪鍵）後續原流程 → `store.save_analysis(analysis)`（`:1589` 不動）。
5. `canonical list`（`cli.py:3781`）零改動——讀同一鍵，數據由遺留變現行。

## 風險

- R1：`canonical["conflicts"]` 遺留行中角色行 vs 術語行無標記區分。處理：角色行判定 = `canonical` 值在角色 master/alias 索引中（`character_identity` 索引）；判不出→ 保守保留（寧留不丟），下輪 F1/remap 自然收斂。
- R2：`test_canonical_vote.py:682-683,1242-1254` 斷言舊落點（R3 語義），必須同步改寫。另全仓 grep `character_conflicts` 確認零殘留。
- R3：陳舊註解 `:1184`「角色 → canonical」諷刺性回歸正確——更新為新落點描述，刪 R3 段；同步 `canonical-dealias.md` §R3/§8。

## 回滾

- 任一驗收失敗 → `git checkout -- trans_novel/pipeline/understanding.py` 回單文件（變更集中一函數 + 測試 + 註解）；盤上書籍無遷移寫入前（首跑 finalize 才遷移）零影響。
