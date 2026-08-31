# prepare 逐章分析 wave 並行化 + 全命令並行審查

## Goal
把 `prepare` 的逐章分析（`understanding.py:124 _map_chapter_evidence`，現行循序）改為 wave 並行（同 prescan 的並行模式）；並產出全命令（prepare/translate/polish/review）的並行現狀審查。

## Requirements
- [R1] `prepare` 逐章分析改 wave 並行：
  - 章按 `chapter_analysis_concurrency` 切 wave；wave 內 `digest_chapter`(fast) + `analyze_chapter`(cheap) 進 ThreadPoolExecutor（LLM 進線程）；落盤 + `_incremental_reconcile` 留主線程（prescan 模式，`preparation.py:373`）。
  - 保留「全回饋」：每 wave 末在主線程做 `_incremental_reconcile` + 暫存落盤，使下一 wave 的 `known_context` 讀到上一 wave 歸併結果（wave 粒度順序）。
- [R2] 新增 config `chapter_analysis_concurrency`（PipelineConfig，預設 4，對齊 `prescan_concurrency`/`review_concurrency`）；用戶 config 設 2。
- [R3] 並行現狀審查：文檔化 prepare/translate/polish/review 四命令的並行狀態與機會（`research/concurrency-review.md`）。
- [R4] `chapter_analysis_concurrency=1` 時行為與現行循序 byte-identical。

## Constraints
- LLM client 線程安全已證：`threading.Lock()` 守 httpx client / event sink / usage（`llm/base.py:26`、`llm/usage.py:155`、providers `gemini.py:166`/`_openai_compatible.py:182`）。
- 落盤一律主線程（原子寫不競爭，prescan 契約）。
- 不改變「全回饋」語義：wave 內各章用同一 `known_context` 快照（wave 起點）；wave 間才推進回饋。

## Acceptance Criteria
- [ ] `chapter_analysis_concurrency=1` → 與現行循序行為 byte-identical（`test_stable_rerun_byte_identical_no_merge`）。
- [ ] `chapter_analysis_concurrency>1` → 逐章 `chapter_analysis` + `source_digest` 齊全；wave 末 `_incremental_reconcile` 生效，下一 wave `known_context` 含上一 wave 歸併結果。
- [ ] 重跑證據不變 → 零 LLM（digest 命中，既有契約測試綠）。
- [ ] `research/concurrency-review.md` 覆蓋 prepare/translate/polish/review 四命令並行狀態 + 機會。
- [ ] `uv run ruff check .` + `uv run pytest` 全綠。

## Notes
- 本任務為複雜任務：需 `design.md` + `implement.md` 完成並審查後才 `task.py start`。
- translate/polish 並行化僅審查記錄，不在本任務實作範圍（留後續獨立任務）。
