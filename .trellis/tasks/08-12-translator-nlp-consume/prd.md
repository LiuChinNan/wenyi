# PRD — translator 直接吃 nlp 標注（nlp_annotations 管線）

## Goal

讓 `translate` 命令的 translator **直接吃 overlay 後 sidecar 的 NLP 標注**
（tok/pos/ner），作為理解輔助提升譯文品質——主上定案 B（meta prd:72-74
原話：「Yes, I want translator to reference or 直接吃 nlp」——不走 glossary
間接通道，overlay 後標注進 translator prompt）。

**本任務 = T03 §3.3 / implement 步驟 4-5 的獨立化**（拆分移交，2026-08-12
定案 A）：T03 收縮為 ledger + prepare-nlp + review-nlp 主體；translator 吃
標注為獨立可驗證交付單元（對齊保證契約 + 既有測試不破 + 標注注入測試）。

## 背景事實（勘察實錘）

- **translator 現況**：`Translator._call_batch`（translator.py:23）不吃 nlp
  標注；僅 glossary extractor 吃 `lexical_evidence` 聚合（extractor.py:34-66）。
  T03 prd:45-48 已記錄此缺口。
- **既有 `render_nlp_annotations`（extractor.py:34）= 間接通道**：吃
  `lexical_evidence` 給 extractor 用（orchestrator:1596,1665 呼叫點）。**與
  T09 新通道不同源**：新通道吃 **sidecar 標注 + ledger overlay 重建**，消費端
  是 translator。兩通道並存，T09 不得改動 extractor 通道。
- **nlp sidecar（現有）**：`state/<book>/nlp/ch{N}.nlp.json`（runstore.py:200-207）
  schema `{chapter, source_lang, analyzer_id, schema_version:1, source_digest,
  segments:[{index, tok[], pos[], ner[]}], lexical_evidence}`；冪等校驗
  `nlp_chapter_is_valid`（runstore.py:304-338，schema 嚴驗 → V1 不遷移）。
- **overlay 重建**：`apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner)`（T03
  refine.py，從 correction ledger 確定性重建 sidecar pos/ner 欄位）。
- **translator 呼叫點**：orchestrator.py:2945 `_process_batch` → :2963
  `translate_batch`（batch = `_pack_contiguous` :2929 連續塊）。
- **對齊保證**：等長數組 + 逐段兜底（translator.py:61-64,107-123），不得破壞。
- **測試模式**：translator 測試 mock `_ask_json`（既有）；extractor 標注測試
  既有（test_extractor）。

## Requirements

1. **translator 直接吃 overlay 後標注**：`Translator._call_batch` 加
   `nlp_annotations: str | None = None`（**render 後字串**，非原始 list[dict]
   ——render 職責在 orchestrator 端，translator 純消費，沿 extractor
   `render_nlp_annotations -> str` 模式；T03 §3.3 原寫 list[dict]，T09 定案
   調整為 str，見 design §2.2 決策軌跡）；
   user prompt 加標注區塊（【專有名詞對照表】後、【前文譯文】前）；system 加
   規則：NLP 標注是**理解輔助**——專名/器官/人名/地點按標注辨識避免誤譯，
   標注與語境衝突以語境為準。
2. **orchestrator 接線**：`_process_batch` 翻譯前載入該章 sidecar
   （`runstore.load_nlp_chapter`）→ `apply_pos_ner_overlay`（讀 ledger
   pos.json/ner.json）→ 傳 translator；**無 sidecar → None 原路退化**。
3. **向後相容**：`nlp_annotations=None` → 區塊省略（空字串占位/條件渲染），
   既有 translator 測試不破、現行為零退化。
4. **不觸既有通道**：不改 extractor 的 `render_nlp_annotations`
   （lexical_evidence 間接通道）——兩通道並存，各自來源/消費端明確。
5. **標注格式**：每段一行壓縮格式（design 定：`{index}: {tok}/{pos}`
   帶 ner 時併列），標注僅源文側（source-side）。

## 依賴

- **T03（ledger + overlay）**：`apply_pos_ner_overlay` 是標注來源（T03 產物）。
  T09 需 T03 overlay 契約穩定；T03 尚 in_progress，T09 在 T03 完成後實作
  或並行（依賴寫在 implement.md，不靠 task 樹位置）。
- **T05（ledger 資料層）**：pos.json/ner.json 讀寫契約。
- 既有：nlp sidecar（runstore）、Agent 基類、translator 對齊保證、prompts
  Template 模式（prompts.py:33-73,503-537）。

## Acceptance Criteria

- [ ] `Translator._call_batch` 接受 nlp 標注參數；user prompt 含標注區塊
      （位置：專有名詞對照表後、前文譯文前）；None → 區塊省略。
- [ ] system prompt 含 NLP 標注規則（理解輔助、語境優先）。
- [ ] orchestrator `_process_batch`：sidecar 存在 → overlay 後標注進
      translator；無 sidecar → None（原路退化，既有測試不破）。
- [ ] 標注壓縮格式符合 design（每段一行、source-side、無 ner 省略）。
- [ ] 既有 translator / orchestrator / extractor 測試全綠（無回歸，479+）。
- [ ] 新增測試 `tests/test_translator_nlp.py`：mock `_ask_json` 驗證 prompt
      含標注區塊；None 不進區塊；overlay 修正生效（pos 覆寫後標注進 prompt）。

## Out of Scope

- correction ledger / refine / overlay 實作（T03）。
- extractor 間接通道（lexical_evidence）——既有行為不動。
- HanLP runner / dict_tags 注入（T06）。
- 命令列（prepare-nlp / review-nlp）——T03/T06/T08。
- LLM 審 ZH 譯文（主上否決）。

## Notes

- 依賴既有：nlp sidecar（runstore）、Agent 基類、translator 對齊保證、
  prompts Template 模式。
- 無新增 DB schema、無 migrate。
- 本任務純 translator/prompts/orchestrator 接線 + 測試，不碰 ledger 寫入。
