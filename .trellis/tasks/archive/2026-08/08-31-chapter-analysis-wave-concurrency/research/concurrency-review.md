# 全命令並行審查（prepare / translate / polish / review）

> 審查目標：盤點各命令的並行狀態、並行參數與機會。證據皆為 file:line。

## 現狀總表

| 命令 | 並行狀態 | 並行參數 | 位置 |
|---|---|---|---|
| prepare-digest | **並行**（各章獨立） | `prescan_concurrency`（預設 4，用戶設 2） | `preparation.py:373` ThreadPoolExecutor + as_completed |
| prepare-chapter_analysis | **循序**（全回饋） | —（本任務目標） | `understanding.py:124` `_map_chapter_evidence` |
| translate | **循序**（rolling context 前向依賴） | — | `translation.py:162` `for ci in targets` |
| polish | **循序**（章內子批，無跨章池） | — | `polish.py:32` `run` |
| review | **並行**（塊級，結果按原塊序合併） | `review_concurrency`（預設 4，用戶設 2） | `review_workflow.py:424/666/1770` |
| annotation_aligner | **並行** | `annotation_alignment_concurrency`（預設 4） | `annotation_aligner.py:366` |

## 逐命令分析

### prepare
- **digest（fast tier）**：各章獨立 → 已並行（`prescan_concurrency`）。
- **chapter_analysis（cheap tier）**：循序，因「全回饋」——`known_context = _render_accumulated(store)` 讀前序章已歸併的 {character/term}（`understanding.py:178`）。
- **本任務**：chapter_analysis 改 wave 並行（wave 內並行 LLM，wave 末主線程 reconcile + 暫存，下一 wave 推進回饋）。

### translate
- 循序逐章（`translation.py:162`）。rolling context（`RollingContext`，最近 N 段）是**前向依賴**：每章翻譯會推進 context，下一章讀到推進後 context。
- **機會**：可 wave 化——每 wave 用 wave 起點的 context 快照，wave 末推進 context。改動面大（要改 `translate_chapter` 的 context 推進語義），留後續獨立任務，本任務僅審查記錄。

### polish
- 循序（`polish.py:32`），章內按字元預算打子批（`translation.py:617` `max_chars_per_batch`），無跨章並行池。
- **機會**：跨章 polish 互相獨立 → 可 wave 並行；章內子批維持。留後續。

### review
- 已並行：塊級（`review_concurrency`），結果按原塊序合併（`review_workflow.py:424/666/1770`）。只讀最終譯文/術語快照。

### annotation_aligner（附帶）
- 已並行（`annotation_alignment_concurrency`，`annotation_aligner.py:366`）。

## 結論與建議
1. **本任務實作**：prepare 的 chapter_analysis wave 並行（wave 模型，保留全回饋到 wave 粒度）。
2. **共用 wave helper**：抽一個「LLM 進線程 + 主線程落盤」的 wave helper，供 prepare/translate/polish 複用，避免三處各寫一套線程池邏輯。
3. **後續任務**：translate / polish 的 wave 並行化（各自獨立任務），沿用同一 helper。
4. **config 統一**：`prescan_concurrency`、`review_concurrency`、`annotation_alignment_concurrency`、`chapter_analysis_concurrency`（新增）預設皆 4；用戶 config 統一設 2。

## 線程安全依據
- LLM client 有 `threading.Lock()` 守共享 httpx client / event sink / usage 計數（`llm/base.py:26`、`llm/usage.py:155`、`llm/providers/gemini.py:166`、`llm/providers/_openai_compatible.py:182`）。
- 落盤一律主線程（原子寫不競爭，prescan 契約 `preparation.py:373`）。
