# PRD：GlossaryExtractor existing 按批源文裁剪

## 為什麼

`GlossaryExtractor.extract` 把 `existing`（既有術語）全量渲染進每次抽取請求
（extractor.py:150 `render_glossary(existing)`），無上限。實測 usage.json：
GlossaryExtractor avg prompt 26,451 tok × 275 次 = 727 萬 prompt token，
全管線第二大消耗，且隨書籍規模線性增長。

## 改什麼

- 呼叫側（`orchestrator._extract_batch_glossary`）在傳入 `existing` 前，
  按批次源文用 `GlossaryStore.terms_in` 裁剪——與 translator 的
  `_chapter_term_snapshot` 同機制。
- 若 `extract` 還有其他呼叫端，逐一確認裁剪責任放在呼叫側（extract 保持
  「給什麼渲染什麼」的純函數語義）。

## 不做什麼

- 不改 `extract()` 簽名與內部邏輯。
- 不改 recurrence matcher 行為。

## 驗收

1. 新增/更新單元測試：existing 含未命中批源文的條目時，斷言送出的
   glossary 只含命中項（可直接斷言 render 後字串或 mock capture）。
2. `uv run pytest tests/ -q -k "glossary or extractor"` 全綠。
3. `uv run ruff check` 通過。
