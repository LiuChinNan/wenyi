# review-apply 搶救通道：中斷 Review 的 issues → 可套用 changes

## Goal

未完成的 Review（running / failed）永遠拿不到 `changes[]`——`ReviewRunStore`
只在 `finish` 時寫入，而中斷時 `patch_records` 為空（fix 階段沒開始）→
`_review_net_changes` 產出零 changes。但這一輪**審校工作已經做完一部分**：
每個已完成 chunk 的 issues 帶著**完整段落改寫文本**（`suggestion`），目前只能
躺在 `reviews/<id>/chunks/*.json` 裡爛掉。

主上裁示：「做 salvage：chunks → changes」。把這些殘料升格成**顯式可選**的
套用來源，走同一套逐段三態閘落盤。

## 前置證據（真書實測，2026-10-26）

| review | status | result.json changes | 殘料 |
|---|---|---|---|
| `review-20261025-155503-220690` | failed (502) | 0 | chunks 13 檔 / 9 檔有 issues（101 條）；`rounds/final/initial_issues.json` 52 條 |
| `review-20261025-162652-899670` | running | 0 | chunks 3 檔 / 1 檔有 issues（11 條）；無 rounds/final |
| `review-20261026-083711-342235` | running | 0 | chunks 10 檔 / 2 檔有 issues（6 條）；無 rounds/final |
| `review-20261026-012513-681949` | completed | 0 | 跑完真的零建議 → **不可搶救**（無殘料） |

`Suggestion` 品質抽驗（ch2）：idx12「漂亮的飯店休息室…」→「乾淨的飯店休息室…」；
idx38「勉強還算穿著衣服…肢體…」→「勉強還穿著衣服…身段…」；idx65「…很讚的」→
「…很棒的」。皆為**整段**改寫，與 `changes[].suggested_target` 同語義。

位置語義：issues 由 chunk（`chunk_base` + offset，基底是 `text_segments`）產生，
`index` = `enumerate(chapter.text_segments)` 位置，與 review-apply 既有座標契約一致
（ch2 實測 `segments` 96 == `text_segments` 96）。

## Requirements

- R1（來源）：搶救只讀三處，全部缺檔/壞檔安靜跳過（fail-soft，不炸）：
  1. `reviews/<id>/rounds/final/initial_issues.json`（有就用，仲裁後聚合，品質最高）
  2. `reviews/<id>/chunks/*.json` 的 `initial_issues` + `issues`（覆蓋 running 記錄）
  3. 剔除集：`rounds/final/dismissed_issues.json` + 各 chunk 的 `dismissed`
     （依 `candidate_id` 或 `(chapter, index, detail)` 比對）——**仲裁駁回的問題不得復活**。
- R2（轉換）：每條 issue →
  `{chapter, index, base_target: None, suggested_target: suggestion,
    review_result: "salvaged", issue_keys: [candidate_id], review_started_at: <源 review 的>}`。
  `suggestion` 非空字串、`chapter`/`index` 為 int（非 bool）、同章位置在範圍內才收；
  其餘逐條丟棄並計 `salvage_invalid`（不靜默改座標）。
- R3（衝突）：同 `(chapter,index)` 多條 issue → 取 `review_round` 最大者，同輪取後出現者；
  若同位置存在**不同**的 suggestion → 計 `salvage_conflict_count`（只留一個，不並列）。
- R4（顯式性）：搶救來源**不自動混入**一般流程：
  - 交互菜單：`changes` 空但有殘料的來源列在**搶救區**（`[s]` 尾標 `可搶救 N 條`），
    選中即納入（選號 = 明確同意）；
  - `--all`：只有加 `--salvage` 才納入搶救來源，否則輸出「跳过 M 个可抢救来源（加 --salvage 纳入）」
    並照常套用一般來源；
  - `--review-id`：`changes` 空但可搶救 → 需 `--salvage`，否則錯誤訊息明示「可用 --salvage 搶救 N 条」。
- R5（落盤契約不變）：搶救行與一般行同走逐段三態閘（冪等 → base → stale）；舊格式
  （`base_target=None`）由 `_SnapshotChain` 以**該源 review 的 `started_at`** 回推 base；
  `applied[]` 的 `review_result` = `"salvaged"`（可追溯：這行不是 fixer patch）。
- R6（顯示）：成功文案追加「含抢救建议 N 条（未经 fix 阶段）」；`summary` 增
  `salvaged_count` / `salvage_conflict_count`。理由行用 issue 自身的
  `type` / `detail` / `suggestion` 組 pool（`issue_keys` = candidate_id），四要素不缺。
- R7（不動）：`changes` 非空的來源**永遠不搶救**（不重複、不疊加）；read-only 契約、
  座標 SSOT、STATUS_DONE 前置閘、`result.json`/`usage.json`/事件契約不變。

## Acceptance Criteria

- [ ] AC1：failed 記錄（真書 `155503` 形狀）`--review-id <id> --salvage` → 搶救行進菜單、
      套用成功、`applied[]` 的 `review_result == "salvaged"`、`summary.salvaged_count` > 0。
- [ ] AC2：未加 `--salvage` 時 `--review-id` 對同記錄報錯並提示 `--salvage`；`--all` 不納入
      搶救來源且輸出跳過提示。
- [ ] AC3：`dismissed` 內的 candidate 不得出現在搶救行（fixture 明確斷言）。
- [ ] AC4：同 (chapter,index) 兩條不同 suggestion → 只留 `review_round` 大者，
      `salvage_conflict_count == 1`。
- [ ] AC5：completed 但零建議且**無殘料**（真書 `012513` 形狀）→ 不可搶救，
      訊息與現行一致（不得誤報可搶救）。
- [ ] AC6：搶救行仍受逐段閘約束：正文已被人改 → `stale_skipped`（不寫）；
      已是建議值 → `skipped_idempotent`；`STATUS_DONE` 章缺 → 前置閘 raise 零寫入。
- [ ] AC7：`uv run pytest tests/ -q` 只餘既有 `test_glimmer_zhtw_smoke` 環境失敗；ruff 綠。

## Out of Scope

- 重跑 LLM 補完中斷 review（那是 `review` 的事）。
- 搶救 `fix_failures` / `partial_patches`（現行真書皆空；`changes` 非空的來源本就走正常路）。
- 自動把搶救結果寫進 `reviews/<id>/result.json`（保持 Review 記錄只讀、零污染）。
