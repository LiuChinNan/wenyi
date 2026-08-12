# Implement — translator 直接吃 nlp 標注（nlp_annotations 管線）

> 依賴順序：**本任務需 T03 的 `apply_pos_ner_overlay`（refine.py）完成後做
> 整合驗證**；管線骨架（prompts + translator 參數 + orchestrator 接線 +
> 測試）可先行，overlay 缺位時以「未 overlay 的 sidecar 原始標注」跑通。
> T03 尚 in_progress——以 T03 完成為 Gate C 前提。

## 執行步驟

1. **`trans_novel/nlp/annotations.py`（新）`render_source_annotations`**
   - `render_source_annotations(segments: list[dict]) -> str`：每段一行
     `{index}: {tok}/{pos}`，ner 非空附 `[{ner}]`；空 → 回 `""`。
   - 測試 `tests/test_annotations.py`：單段/多段/無 ner/空輸入。

2. **`trans_novel/agents/prompts.py`**
   - **保留 `TRANSLATOR_SYSTEM` 模板本體不動**（byte 相容）；NLP 標注規則
     （理解輔助、語境優先、不機械照搬）由 translator 端**僅在
     `nlp_annotations` 非空時動態附加**（design §2.1 定案，None 時 system
     prompt 與現況 byte 相同）。
   - `TRANSLATOR_USER` 加 `$nlp_annotations` 占位（【專有名詞對照表】後、
     【前文譯文】前；空字串占位 → None 時 user 區塊省略、byte 相同）。
   - `_DEFAULTS` 加 `"nlp_annotations": ""`（prompts.py:503-537 模式）。
   - 測試：render 含標注時區塊出現；空時與現況 byte 相同；system 規則僅
     非空時附加。

3. **`trans_novel/assemble/translator.py`**
   - `_call_batch` 加 `nlp_annotations: str | None = None`（末位）；user
     render 傳 `nlp_annotations=nlp_annotations or ""`；`_translate_one` /
     `translate_batch` 透傳。
   - 測試：mock `_ask_json` 驗證 prompt 含標注區塊；None 不進區塊；既有
     translator 測試不破（對齊保證 translator.py:61-64,107-123）。

4. **`trans_novel/pipeline/orchestrator.py`**
   - 新輔助 `_load_overlay_annotations(store, ci, chapter_obj)`：沿
     `_load_lexical_evidence` 模式（:372-384）——`nlp_chapter_is_valid`
     校驗 → `load_nlp_chapter` → `apply_pos_ner_overlay` →
     `render_source_annotations`；無效 → None。
   - `_process_batch`（:2945）：`translate_batch` 呼叫（:2963）加
     `nlp_annotations=`。
   - 測試：無 sidecar → None（既有測試不破）；有 sidecar → 標注傳入。

5. **`tests/test_translator_nlp.py`（新）**
   - mock `_ask_json`：含標注區塊；None 不進區塊；overlay 修正生效
     （pos 覆寫後標注進 prompt）。
   - **整合 Gate C（T03 overlay 完成後）**：真 sidecar + ledger →
     overlay → prompt 含修正後標注。

## 驗收命令

```bash
uv run pytest tests/test_annotations.py tests/test_translator_nlp.py -q   # 新增
uv run pytest tests/test_translator.py tests/test_pipeline.py -q          # 既有不破
uv run pytest tests/ -q                                                   # 全套件（479+）
uv run ruff check trans_novel/nlp/annotations.py trans_novel/agents/prompts.py trans_novel/assemble/translator.py trans_novel/pipeline/orchestrator.py
```

## Review Gates

- 每步完成跑對應測試。
- Gate A（步驟 1-3 完成）：prompt 渲染含/不含標注皆正確、translator 測試綠。
- Gate B（步驟 4 完成）：orchestrator 無 sidecar 退化、既有測試不破。
- Gate C（T03 overlay 合併後）：整合驗證 overlay 標注進 prompt；
  `trellis-check` 審跨層（prompts/translator/orchestrator/nlp）。
- 完成後：全套件綠才算完成；translator 對齊保證測試破 → 回步驟 3 修。

## Rollback

- 步驟 1-2 失敗：只動新增 annotations.py + prompts 占位，translator 不動。
- 步驟 3-4 失敗：呼叫點不傳 `nlp_annotations=` 即恢復現行為（參數有預設、
  向後相容設計）。
- 全程無 DB schema 變更、無 migrate、無破壞性操作。
