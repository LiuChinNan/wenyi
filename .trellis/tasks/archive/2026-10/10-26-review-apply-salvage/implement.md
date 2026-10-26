# Implement — review-apply salvage

## 順序（每步跑 targeted test 再下一步）

1. `trans_novel/pipeline/review_salvage.py`（新檔）：
   - `SalvageCatalog` dataclass：`changes / conflicts / invalid / source`
   - `load_catalog(run_dir, review_id, started_at) -> SalvageCatalog`
   - `count_salvageable(run_dir, review_id, started_at) -> int`（菜單用，內部呼叫同解析）
   - 解析優先序、dismissed 剔除、同位置衝突（見 design §2-§3）
2. `review_apply.py`：
   - `ReviewCandidate.salvageable_count`（`_build_candidate`：`change_count == 0` 才掃）
   - `_list_candidates -> (viable, salvageable, excluded)`（第三 list；excluded 理由附
     `可 --salvage 搶救 N 条` 當 salvageable>0）
   - `run(..., salvage: bool = False)`：
     - `review_id` 路徑：`candidate.change_count == 0 and candidate.salvageable_count and not salvage`
       → `ValueError`（明示 `--salvage`）
     - `apply_all` / 無回呼：`presented = viable + (salvageable if salvage else [])`
     - `select_reviews`：`presented = viable + salvageable`（菜單即同意）
     - `_merge_results` 展開搶救候選（`review_result="salvaged"` + pool 注入 issue）
   - `summary` 增 `salvaged_count` / `salvage_conflict_count`（含 `_cancelled_outcome` 零值）
3. `cli.py`：`--salvage` 選項；菜單搶救區尾標 `[搶救 N 條]`；`--all` 未帶 flag 時
   印「跳过 M 个可抢救来源（加 --salvage 纳入）」；成功文案 `，含抢救建议 N 条（未经 fix 阶段）`；
   docstring 更新。
4. `tests/test_review_salvage.py`（新檔）＋ `tests/test_review_apply.py` 增補：
   fixture helper `_write_salvage_chunks`；AC1-AC6 對應測試。
5. `.trellis/spec/backend/review-pipeline.md` §Scenario 增「搶救通道」小節 + Error Matrix
   + Tests Required。

## 驗收

```bash
uv run pytest tests/test_review_salvage.py tests/test_review_apply.py -q
uv run pytest tests/ -q        # 只許既有 test_glimmer_zhtw_smoke 2 支環境失敗
uv run ruff check trans_novel/ tests/
uvx ruff@0.12.7 format --check trans_novel/pipeline/review_salvage.py
```

真書演練（parent）：`--review-id review-20261025-155503-220690 --salvage --chapter 2`。

## 回滾點

- 每步一個 commit 粒度；`review_salvage.py` 獨立可 revert（`review_apply` 只在
  `salvage` 路徑 import 它）。
