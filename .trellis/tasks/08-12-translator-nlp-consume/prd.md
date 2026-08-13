# PRD — translator 直接吃 nlp 標注（nlp_annotations 管線，v12 同步）

> **版本狀態（2026-08-12）：v12 CURRENT**。本任務主體已是 v12 精神（overlay
> 即時、None 退化），本版同步修正載體命名（pos.json/ner.json → **corrections
> .json 單檔**）+ overlay 新簽名（含 threshold kwarg）+ refined 綁 source_digest
> 提及，並補 v12 決策軌跡引用。
>
> 設計依據：`flow-diagrams.md` 圖 5（translate 吃標注，v12）+ 圖 2
> （corrections.json 契約）+ `glossary-guidelines.md` §6.4（消費鏈）+
> `08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md` §8（v12）。

## Goal

讓 `translate` 命令的 translator **直接吃 overlay 後 sidecar 的 NLP 標注**
（tok/pos/ner），作為理解輔助提升譯文品質——主上定案 B（原話：「Yes, I want
translator to reference or 直接吃 nlp」——不走 glossary 間接通道，overlay 後
標注進 translator prompt）。

**本任務 = T03 §3.3 / implement 步驟 4-5 的獨立化**（拆分移交，2026-08-12
定案 A）：T03 收縮為 corrections.json + prepare-nlp + review-nlp 主體；
translator 吃標注為獨立可驗證交付單元（對齊保證契約 + 既有測試不破 + 標注
注入測試）。

## 重排願景關聯（2026-08-13 主上裁示）[2026-08-13 補]

> 「我要引入 nlp + tok + ner 就是要以後要做全書重新排版。很明顯，\u3000 是
> 小段落的分隔，可以視為以後重新排版的 `<br/>`。」（主上原話，一字不改）

**意圖鏈**：translator 消費 sidecar 標注（L5）時，是「重排資產」的消費者之一——
不是唯一消費端，重排渲染器是未來的另一消費端。因此：
- sidecar = 只讀 raw baseline（寫入者僅 HanLP runner），translator 的 overlay
  （`apply_pos_ner_overlay`）是即時純函數，不落盤、不寫 sidecar；
- 消費端依 `segments[].index` 值配對、**禁用數組位置**（sidecar 含空段時位置會
  偏移——空段是 L0/L1 空行邊界載體，不能跳過）；
- EOS 句界投影 `sentences`（L3/L4）消費前需校驗 `analyzer_id` 複合身分
  （`"<mtl>|eos:<eos_model>"`）——EOS 開關/換模型 → 舊 sidecar 判無效重跑；
- `"".join(sentences) == source` 逐字元契約（含 `\u3000`/`…` 排版線索）是
  translator 讀取投影的合法性前提。

契約 SSOT：`.trellis/spec/backend/layout-clues-reflow.md` §3-§4。

## 主上原話（v12 決策依據，勿再犯）

> **定案 B（translator 直接吃 nlp）**：「Yes, I want translator to reference
> or 直接吃 nlp」——不走 glossary 間接通道，overlay 後標注進 translator prompt。

> **定案 A（側車/載體）**：「Why must splited to so many json? Keep source,
> final update state in one json?」——修正載體合一為 **corrections.json**
> （POS+NER 靠 `kind` 區分），非 pos.json/ner.json 雙檔。

> **價值排序（主上原話）**：「nlp 很快還比較好但又沒那麼好 60 分而已。LLM
> REVIEW 修過才 80 分，我還能續修才重要才 100 分。」——raw 非資產，貴的是
> LLM（cloud）；設計核心 = 讓主上續修順暢。overlay 是消費端即時純函數
> （**不落盤、不寫 sidecar**；sidecar = 只讀 raw baseline，HanLP runner 唯一
> 寫入者）。

## 決策軌跡（選了什麼 / 否決了什麼 / 為什麼）

### 定案 B vs 走 glossary 間接通道（為何不走）

- **選了什麼（定案 B，主上原話）**：translator **直接吃** overlay 後 nlp 標注
  ——「Yes, I want translator to reference or 直接吃 nlp」。
- **否決了什麼**：否決「translator 只走既有 extractor 間接通道（lexical_evidence
  聚合，extractor.py:34-66）」的選項 A 變體。extractor 通道餵的是 glossary
  抽取聚合，**不是源文 POS/NER 標注**；translator 需要的是「源文標注作理解
  輔助」，兩者資料不同源、用途不同。
- **為什麼**：主上要**直接吃**（原話），不走間接；且間接通道無法把「已 overlay
  修正的源文標注」進 translator prompt。兩通道並存、各自來源/消費端明確
  （見 §背景事實 / design §3）。
- **代價**：需新開一條標注入 translator 的管線（本任務），不能靠既有 extractor
  通道順手補；換來 translator 拿到修正後標注、譯文品質提升。

### `nlp_annotations: list[dict] → str` 決策（render 職責單一化）

- **T03 §3.3 原設計**：`nlp_annotations: list[dict] | None = None`
  （設計 §3.5，translator 直接吃原始 list[dict] 標注）。
- **T09 定案調整**：改為 **render 後字串 `str | None`**。
- **為什麼**：① render 職責單一化——orchestrator 端產字串、translator 純消費，
  沿既有 extractor `render_nlp_annotations -> str` 模式（extractor.py:34）；
  ② translator 不需依賴 corrections/sidecar 資料結構（低耦合）；③ prompt
  注入本就是字串拼接。T03 §3.3 的 list[dict] 屬早期設計，T09 以 str 為準
  （早期設計保留於 Appendix A DEPRECATED，不刪）。

### 定案 A 拆分移交（T03 §3.3 → T09 獨立可驗證交付單元）

- **2026-08-12 主上定案 A 拆分**：T03 收縮為 corrections.json + prepare-nlp +
  review-nlp 主體；**translator 吃標注拆為獨立可驗證交付單元（本任務 T09）**。
- **為什麼拆**：translator 消費標注有獨立驗收面——對齊保證契約（等長數組 +
  逐段兜底）不破、既有 translator/orchestrator 測試不破（479+）、標注注入測試
  獨立（`test_translator_nlp.py`）。T03 已是大而複雜的閉環任務，把 translator
  消費並入會使單一任務過載；拆出 T09 讓「消費端接線」可獨立實作、獨立驗證、
  獨立驗收（meta prd 三定案 2「> 實作移交 T09」；T03 prd requirement 3）。

## Oracle finding → 裁定 → 處理（ora-1 review 2026-08-12）

| # | Oracle finding | 裁定 | 處理 |
|---|---|---|---|
| ① | system prompt 若固定含 NLP 標注規則，`nlp_annotations=None` 時 system 會改變 → byte 相同承諾不成立 | **接受** | system 規則**僅有標注時動態加入**（translator render 時 `if nlp_annotations: system += 規則段`）；None 時 system byte 相同，既有測試不破。見 design §2.1 |
| ② | `render_source_annotations` 落點未明，恐併入 T03 refine.py（模組所有權模糊） | **接受** | **由 T09 新增於 `trans_novel/nlp/annotations.py`**（renderer 唯一位置），不併入 T03 refine.py；T03 專注 corrections/refine/overlay 核心。見 design §2.5 |

> 來源：`ora-1 review 2026-08-12`（HANDOFF_0812_2351 §2 同系列；本兩條為
> translator-nlp-consume 專屬，其餘 P1/P2 裁定屬 T03，見該 HANDOFF）。

## 背景事實（勘察實錘）

- **translator 現況**：`Translator._call_batch`（translator.py:23）不吃 nlp
  標注；僅 glossary extractor 吃 `lexical_evidence` 聚合（extractor.py:34-66）。
  T03 prd:45-48 已記錄此缺口。
- **既有 `render_nlp_annotations`（extractor.py:34）= 間接通道**：吃
  `lexical_evidence` 給 extractor 用（orchestrator:1596,1665 呼叫點）。**與
  T09 新通道不同源**：新通道吃 **sidecar 標注 + corrections overlay 即時套用**
  （消費端純函數，不落盤），消費端是 translator。兩通道並存，T09 不得改動
  extractor 通道。
- **nlp sidecar（現有）**：`state/<book>/nlp/ch{N}.nlp.json`（runstore.py:200-207）
  schema `{chapter, analyzer_id, source_digest, segments:[{index, tok[], pos[],
  ner[]}], lexical_evidence}`（**T05（2026-08-13）[定]**：`source_lang` /
  `schema_version` 已移除——主上裁示「不要 json schema version」+ 零讀者；
  segments 與 chapter JSON 同構，消費端以 index 值配對）；冪等校驗
  `nlp_chapter_is_valid`（runstore.py:304-338，**T05：source_digest + analyzer_id
  兩項**，含舊欄位的檔仍判有效、不重跑；「V1 不遷移」語意 = confidence/
  provenance 不進 sidecar）。
  **v12：sidecar = 只讀 raw baseline，寫入者僅 HanLP runner。**
- **overlay 純函數**：`apply_pos_ner_overlay(sidecar, corrections,
  threshold=config.nlp.confidence_upper)`（T03 refine.py，從 corrections 確定性
  重建 sidecar pos/ner 欄位；**含 threshold kwarg，消費端即時呼叫，不落盤**）。
- **corrections.json（修正 SSOT，T03 產物）**：`state/<book>/nlp/corrections.json`
  單檔、POS+NER 帶 `kind`；`refined[chapter]` 綁 `source_digest`（P1-2，kinds +
  digest 全匹配才視為已 refined）；NER from 必填、msra span label（P1-1）。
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
   （`runstore.load_nlp_chapter`）→ `apply_pos_ner_overlay(sidecar,
   corrections, threshold=config.nlp.confidence_upper)`（讀 **corrections.json**
   ——T03 產物，非 pos.json/ner.json）→ render → 傳 translator；**無 sidecar →
   None 原路退化**。
3. **向後相容**：`nlp_annotations=None` → 區塊省略（空字串占位/條件渲染），
   既有 translator 測試不破、現行為零退化。**system 規則僅有標注時動態加入**
   （None 時 byte 相同承諾）。
4. **不觸既有通道**：不改 extractor 的 `render_nlp_annotations`
   （lexical_evidence 間接通道）——兩通道並存，各自來源/消費端明確。
5. **標注格式**：每段一行壓縮格式（design 定：`{index}: {tok}/{pos}`
   帶 ner 時併列），標注僅源文側（source-side）。

## 依賴

- **T03（corrections + overlay）**：`apply_pos_ner_overlay` 是標注來源（T03
  產物，含 threshold kwarg；**corrections.json 是標注修正 SSOT**）。T09 需
  T03 overlay 契約穩定；T03 尚 in_progress，T09 在 T03 完成後實作或並行（依賴
  寫在 implement.md，不靠 task 樹位置）。
- **T05（corrections 資料層）**：corrections.json 讀寫契約（
  `load_corrections` 嚴格校驗，P1-5）。
- 既有：nlp sidecar（runstore）、Agent 基類、translator 對齊保證、prompts
  Template 模式（prompts.py:33-73,503-537）。

## Acceptance Criteria

- [ ] `Translator._call_batch` 接受 nlp 標注參數；user prompt 含標注區塊
      （位置：專有名詞對照表後、前文譯文前）；None → 區塊省略。
- [ ] system prompt 含 NLP 標注規則（理解輔助、語境優先）——**僅有標注時動態
      加入**，None 時 system byte 相同（既有測試不破）。
- [ ] orchestrator `_process_batch`：sidecar 存在 → `apply_pos_ner_overlay
      (sidecar, corrections, threshold=config.nlp.confidence_upper)` 後標注進
      translator；無 sidecar → None（原路退化，既有測試不破）。
- [ ] 標注壓縮格式符合 design（每段一行、source-side、無 ner 省略）。
- [ ] 既有 translator / orchestrator / extractor 測試全綠（無回歸，479+）。
- [ ] 新增測試 `tests/test_translator_nlp.py`：mock `_ask_json` 驗證 prompt
      含標注區塊；None 不進區塊；overlay 修正生效（pos 覆寫後標注進 prompt）。

## Out of Scope

- corrections / refine / overlay 實作（T03）。
- extractor 間接通道（lexical_evidence）——既有行為不動。
- HanLP runner / dict_tags 注入（T06）。
- 命令列（prepare-nlp / review-nlp）——T03/T06/T08。
- LLM 審 ZH 譯文（主上否決）。

## Notes

- 依賴既有：nlp sidecar（runstore）、Agent 基類、translator 對齊保證、
  prompts Template 模式。
- 無新增 DB schema、無 migrate。
- 本任務純 translator/prompts/orchestrator 接線 + 測試，不碰 corrections
  寫入；不 overlay 落盤（sidecar 只讀 raw，寫入者僅 HanLP runner）。
- **v12 相對早期設計的最小差異**：修正載體命名（pos.json/ner.json →
  corrections.json）+ overlay 簽名（含 threshold kwarg）+ refined 綁
  source_digest 提及；其餘（overlay 即時、None 退化、system 動態規則）既有。

---

## Appendix A — DEPRECATED 早期 list[dict] 設計（2026-08-12，T09 str 定案）

> Deprecated by T09 str 定案（2026-08-12）。保留決策軌跡，不刪。

- **T03 §3.3 原設計**（意圖原典 §3.5 / T03 早期）：
  `Translator._call_batch` 加 `nlp_annotations: list[dict] | None = None`，
  user prompt 加 `$nlp_annotations` 區塊、system 加規則。
- **被 T09 調整為**：`str | None`（render 後字串，render 職責在 orchestrator 端，
  translator 純消費，沿 extractor `render_nlp_annotations -> str` 模式；
  見上方「`list[dict] → str` 決策」）。
- **保留原因**：list[dict] 是決策軌跡的一部分（選了 str 而非 list 的理由，
  未來 AI 需知），不刪；現行以 str 為準（見 Requirements 1 / design §2.2）。
- 另：早期設計曾以「overlay 重建」描述套用——**v12 改為「消費端即時純函數
  不落盤」**（sidecar 只讀 raw，寫入者僅 HanLP runner），不得誤讀為落盤重建。
