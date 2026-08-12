# Design — translator 直接吃 nlp 標注（nlp_annotations 管線）

> 拆分移交自 T03 §3.3 / implement 步驟 4-5（2026-08-12 主上定案 A）。本設計
> 以 T03 §3.3 為基底獨立化，並補足與既有 extractor 間接通道的界線。

## 1. 資料流

```
translate 流程（orchestrator._process_batch → translate_batch）：
sidecar ch{N}.nlp.json ─┬─ 無/校驗不過 ───────────────► nlp_annotations=None（原路退化）
                        └─ 有效 ─► apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner)
                                   └─► segments[].tok/pos/ner（overlay 後確定性標注）
                                        └─► render_source_annotations(segments) → str
                                             └─► Translator._call_batch(nlp_annotations=...)
                                                  └─► user prompt 標注區塊 + system 規則
```

## 2. 模組變更

### 2.1 `trans_novel/agents/prompts.py`

- `TRANSLATOR_SYSTEM`：加規則（編號維持既有序列，見下方「規則插入」）：
  「源文 NLP 標注（tok/pos/ner）是理解輔助——專名/器官/人名/地點按標注
  辨識，避免誤譯；標注與語境衝突時以語境為準，不得機械照搬標注」。
  **> 定案（ora-1 review 2026-08-12）：system 規則**僅在有標注時動態加入**
  （translator render 時 `if nlp_annotations: system += 規則段`）——否則
  system prompt 改變，`nlp_annotations=None` 時 byte 相同承諾不成立。
  system 模板本體不動，規則段由 translator 端條件拼接。
- `TRANSLATOR_USER`：在【專有名詞對照表】區塊後、【前文譯文】前插入
  `$nlp_annotations` 占位（Template 條件占位或空字串，None → 區塊省略，
  輸出與現況 byte 相同——user 區塊以空字串占位達成，system 規則動態條件）。
- `_DEFAULTS`：加 `nlp_annotations` 預設空（prompts.py:503-537 模式）。

### 2.2 `trans_novel/assemble/translator.py`

> **決策軌跡（list[dict] → str）**：T03 §3.3 原設計 `nlp_annotations:
> list[dict] | None`。T09 定案調整為 **render 後字串 `str | None`**——
> 理由：① render 職責單一化，orchestrator 端產字串、translator 純消費，
> 沿既有 extractor `render_nlp_annotations -> str` 模式（extractor.py:34）；
> ② translator 不需依賴 ledger/sidecar 資料結構（低耦合）；
> ③ prompt 注入本就是字串拼接。T03 §3.3 的 list[dict] 屬早期設計，
> T09 以 str 為準（T03 標記移交時保留原軌跡，不刪）。

- `Translator._call_batch` 加 `nlp_annotations: str | None = None`（末位、
  有預設，向後相容）；`_translate_one` / `translate_batch` 透傳。
- user prompt render 傳 `nlp_annotations=nlp_annotations or ""`；
  None/空 → 區塊省略（既有測試 byte 不變）。
- **對齊保證不破**：標注僅進 prompt 字串，不觸發等長數組/逐段兜底邏輯
  （translator.py:61-64,107-123）。

### 2.3 `trans_novel/nlp/refine.py`（T03 產物，T09 消費）

- `apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner)`：T03 實作，
  T09 不重寫。T09 依賴其輸出 segments[].tok/pos/ner 為 overlay 後確定性值。
- T09 不呼叫、不測試 refine/ledger 內部——只消費 overlay 結果。

### 2.4 `trans_novel/pipeline/orchestrator.py`

- 新輔助 `_load_overlay_annotations(store, ci, chapter_obj)`（或沿用
  `_load_lexical_evidence` 模式 :372-384）：
  - `store.nlp_chapter_is_valid(ci, analyzer_id=...)` 校驗（runstore.py:304）；
  - 有效 → `load_nlp_chapter(ci)` → `apply_pos_ner_overlay(...)` →
    `render_source_annotations(segments)`；
  - 無效/缺檔 → None（與 extractor 退化一致）。
- `_process_batch`（:2945）：呼叫 `translate_batch` 前載入 overlay 標注，
  傳 `nlp_annotations=`（:2963 呼叫點加參數）。

### 2.5 `trans_novel/nlp/annotations.py`（新，**T09 擁有**——renderer 唯一位置）

> **定案（ora-1 review 2026-08-12）**：`render_source_annotations` 由 T09
> 新增於 `trans_novel/nlp/annotations.py`，為 translator 標注 renderer 的
> 唯一位置；不併入 T03 refine.py（T03 專注 ledger/refine/overlay 核心，
> render 屬消費端管線，歸 T09）。T09 implement 固定新增此檔，無跨任務
> 模組所有權模糊。

- `render_source_annotations(segments: list[dict]) -> str`：
  每段一行壓縮格式 `{index}: {tok}/{pos}`，ner 非空時附 `[{ner}]`；
  無標注 → 回空串（與 extractor.render_nlp_annotations 空串退化一致，
  extractor.py:34-66 模式）。

## 3. 與既有 extractor 間接通道的界線（不變契約）

| 通道 | 來源 | 消費端 | 格式 |
|---|---|---|---|
| extractor 間接（既有）| lexical_evidence 聚合 | GlossaryExtractor（:1596,1665）| extractor.py:34-66 |
| translator 直接（T09）| sidecar + ledger overlay | Translator._call_batch | 新 render_source_annotations |

- 兩通道並存、各自來源/消費端明確；T09 **不修改** extractor.py /
  `render_nlp_annotations` / `_load_lexical_evidence`。
- glossary.db 仍是 SSOT；ledger 是修正 SSOT（T03 契約，T09 不觸）。
- sidecar V1 schema 不遷移（confidence/provenance 留 ledger，runstore
  `nlp_chapter_is_valid` 嚴驗 :304-338）。

## 4. 向後相容 / 回滾

- `nlp_annotations=None` → prompt 與現況 byte 相同 → 既有 translator /
  orchestrator 測試不破（479+）。
- 回滾：呼叫點不傳參即恢復現行為（參數有預設）。
- 無 DB schema 變更、無 migrate、無破壞性操作。

## 5. 風險

- **overlay 依賴 T03**：T09 消費 `apply_pos_ner_overlay`，需 T03 完成後
  overlay 才有實作——T09 與 T03 的依賴順序寫入 implement.md（不靠 task
  樹位置）。T09 可先以「未 overlay 的 sidecar 原始標注」跑通管線測試，
  再等 T03 overlay 後做整合驗證。
- **prompt 長度**：標注壓縮格式控制篇幅（每段一行）；長章標注量大時
  不超過 token 預算（設計目標：章級數 KB 級）。
- **標注與語境衝突**：system 規則明示語境優先，避免 LLM 機械照搬標注。
