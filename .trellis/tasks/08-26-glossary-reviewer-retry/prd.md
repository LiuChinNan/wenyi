# Glossary reviewer 缺 complete 標記時重試（--apply 中止修復）

## Goal

`trans_novel glossary-review *All.epub --apply` 在第一批即拋 `GlossaryReviewError: completion_marker_missing`，整輪中止。根因：`glossary_reviewer.py:72-73` 對模型輸出要求 `"complete": true`，但 fast-tier 模型偶發漏給該標記（與本任務 R3 prompt 改動無關——`complete` 指示在 prompt 中完好）。原 dry-run 能成功產 1806 條，證明非截斷（max_tokens 充足），純屬模型隨機波動。

## Requirements

- R1：`GlossaryReviewer.review_terms` 在遇 `malformed_json` 或 `completion_marker_missing` 時，對同一批次重試（最多 2 次額外嘗試，共 3 次）；`response_not_object` 為確定性錯誤，不重試直接 raise。
- R2：重試後仍失敗才 raise 最後一個 error；成功取得 `complete:true` 且 `reviews` 為 list 即採用。
- R3：保留協議嚴格性（仍要求 `complete`），只加韌性；不弱化契約、不改 prompt。

## Out of Scope

- 不改 reviewer prompt（complete 指示保持）。
- 不動 max_tokens（原 run 已證充足）。
- 不處理條目級畸形（仍條目級丟棄，不受影響）。

## Acceptance Criteria

- [ ] `uv run ruff check trans_novel/agents/glossary_reviewer.py` 通過。
- [ ] `uv run pytest tests/ -k "glossary or reviewer"` 全綠；`test_malformed_output_handling_and_no_db_change`（缺 complete 仍 raise）仍通過（重試後仍缺 → raise）。
- [ ] 邏輯驗證：重試只對 `malformed_json` / `completion_marker_missing` 生效；`response_not_object` 一次即 raise。

## Notes

輕量級 bug fix，PRD-only。
