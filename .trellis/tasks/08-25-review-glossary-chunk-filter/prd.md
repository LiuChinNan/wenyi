# PRD：審校術語表按 chunk 源文裁剪

## 為什麼

實測（state/全人類…_All/reviews/review-20260825-174041-648998/rounds/001/initial/
initial-r1-ch2-base213-n128-attempt1.json）：全書審校每個 chunk 請求注入**未過濾的全量
術語表**——當時 492 條 = 29,458 字元，佔 user prompt 的 75%（正文對照僅 9,898 字元）。
現在 glossary.db 已達 1806 條，全量渲染 ≈ 108,696 字元 ≈ 54k token/請求；約 50 個
chunk 重複發送同一份表，僅審校就多燒數百萬 token。

翻譯/潤色路徑已有 `glossary_scope=chapter` 保護（orchestrator.py:3335、3420），
唯獨審校路徑漏了：`run_review` → `load_terms_readonly`（全量）→ `_review_round`
→ `_review_chapter` → `reviewer.review_result` → `render_glossary`，中間零過濾。

## 改什麼

- 審校路徑在呼叫 `reviewer.review_result` 前，按 chunk 源文用
  `GlossaryStore.terms_in` 裁剪術語表（與 translator 的章級裁剪同一機制）。
- 建議落點：`_review_chapter.review_once` 內，對 `srcs` 做一次 `terms_in` 過濾。
- `BookEvidenceIndex` 的證據索引仍用全量 `all_terms`（取證工具需要全書視野），不動。

## 不做什麼

- 不改翻譯/潤色路徑。
- 不改 `render_glossary` 輸出格式。
- 不新增配置項（審校一律按 chunk 裁剪，無「全量表」需求）。

## 驗收

1. 新增單元測試：構造含 2 條術語的庫、chunk 源文只命中 1 條，斷言
   reviewer 收到的 glossary_terms 只含命中項。
2. `uv run pytest tests/test_orchestrator.py tests/test_review_agent.py -q` 全綠。
3. `uv run ruff check trans_novel/ 通過。
