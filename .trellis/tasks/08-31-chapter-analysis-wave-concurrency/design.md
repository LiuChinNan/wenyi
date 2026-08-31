# Design — prepare 逐章分析 wave 並行 + 全命令並行審查

## 1. 並行現狀（證據）

| 命令 | 並行狀態 | 並行參數 | 位置 |
|---|---|---|---|
| prepare-digest | 並行（各章獨立） | `prescan_concurrency` | `preparation.py:373` ThreadPoolExecutor |
| prepare-chapter_analysis | **循序**（全回饋） | —（本任務目標） | `understanding.py:124 _map_chapter_evidence` |
| translate | **循序**（rolling context 前向依賴） | — | `translation.py:162 for ci in targets` |
| polish | **循序**（章內子批，無跨章池） | — | `polish.py:32 run` |
| review | 並行（塊級，結果按原塊序合併） | `review_concurrency` | `review_workflow.py:424/666/1770` |
| annotation_aligner | 並行 | `annotation_alignment_concurrency` | `annotation_aligner.py:366` |

## 2. wave 模型（prepare chapter_analysis）

- `todo` 按 `chapter_analysis_concurrency` 切 wave（wave 大小 N）。
- wave 內：`ThreadPoolExecutor` 提交 `digest_chapter`(fast) + `analyze_chapter`(cheap)；`as_completed` 主線程收結果。
- wave 末（主線程）：`save_chapter`（寫 `chapter_analysis` + `source_digest` 到 `loaded[ci].meta`）、`save_character_evidence` / `save_term_evidence` 暫存、`_incremental_reconcile(store, book_brief)`。
- 全回饋門控：下一 wave 的 `known_context = _render_accumulated(store)` 讀到上一 wave 歸併結果。
- 線程安全：LLM 進線程、落盤留主線程（prescan 契約）；LLM client 有 `threading.Lock()` 保護。
- 邊界：wave 內各章用同一 `known_context` 快照（wave 起點）；wave 間才推進回饋。

## 3. config
- `PipelineConfig` 加 `chapter_analysis_concurrency: int = 4`（對齊 `prescan_concurrency`/`review_concurrency` 預設 4）；yaml 段加同名字段（`config.py:81-83` 區）。用戶 config 設 2。

## 4. 全命令並行機會（審查結論）
- **prepare**：digest 已並行；chapter_analysis 本任務 wave 化。
- **translate**：循序（rolling context 前向依賴，`translation.py:162`）。機會：rolling context 是「最近 N 段」前向狀態，可 wave 化（每 wave 用 wave 起點 context 快照，wave 末推進 context）。改動面大 → 留後續獨立任務。
- **polish**：循序（`polish.py:32`，章內子批）。機會：跨章 polish 互相獨立，可 wave 並行；章內子批維持。
- **review**：已並行（塊級，`review_concurrency`）。
- **annotation_aligner**：已並行（`annotation_alignment_concurrency`）。
- 建議：抽一個共用 wave helper（LLM 進線程 + 主線程落盤），供 prepare/translate/polish 複用；本任務只實作 prepare，translate/polish 並行化留後續。

## 5. 取捨
- wave 模型保留「全回饋」到 wave 粒度；wave 內章互不可見（同批用同一快照）。
- 不破壞既有契約：`test_stable_rerun_byte_identical_no_merge`（重跑零 LLM）、`test_removed_evidence_character_is_removed_from_bible`。
- `chapter_analysis_concurrency=1` 時逐位元與現行循序一致（byte-identical）。
