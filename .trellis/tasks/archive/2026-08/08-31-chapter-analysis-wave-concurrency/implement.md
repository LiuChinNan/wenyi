# Implement — 執行計畫

## 順序清單
1. **config**：`config.py` 加 `chapter_analysis_concurrency`（yaml 段 + PipelineConfig，預設 4）。[done]
2. **wave 重構**：`understanding.py:_map_chapter_evidence` 改 wave 並行（ThreadPoolExecutor + 主線程 `_incremental_reconcile`）。[done]
3. **wave 單測**：`tests/test_evidence_merge.py::TestChapterAnalysisWaveConcurrency` 驗證 wave 末 reconcile + 下一 wave `known_context` 推進。[done]
4. **並行審查文檔**：寫 `research/concurrency-review.md`（四命令並行狀態 + 機會）。[done]
5. **驗證**：`uv run ruff check` + `uv run pytest`。[done]

## 驗收命令
- `uv run ruff check .` → 0 錯誤
- `uv run pytest` → 全綠（含 `test_stable_rerun_byte_identical_no_merge`、`test_removed_evidence_character_is_removed_from_bible`）

## Review Gates
- Gate 1：config 加完 → 確認 `chapter_analysis_concurrency` 讀取路徑正確（yaml 段 + dataclass 欄位 + 默認值）。
- Gate 2：wave 重構完 → 單測覆蓋「wave 末 reconcile + 下一 wave known_context 推進」+「concurrency=1 byte-identical」。
- Gate 3：並行審查文檔 → 主上審查四命令結論。

## Rollback 點
- 每步獨立可回滾：config 回滾 = 刪欄位；wave 重構回滾 = 還原循序 loop；審查文檔 = 刪文件。
