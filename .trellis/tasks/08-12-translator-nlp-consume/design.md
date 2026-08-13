# Design — translator 直接吃 nlp 標注（nlp_annotations 管線，v12 同步）

> **版本狀態（2026-08-12）：v12 CURRENT**。主體已 v12 精神（overlay 即時、
> None 退化），本版同步：修正載體命名（pos.json/ner.json → **corrections.json
> 單檔**）+ overlay 新簽名（含 threshold kwarg）+ refined 綁 source_digest
> 提及 + 補 v12 決策軌跡引用。
>
> 拆分移交自 T03 §3.3 / implement 步驟 4-5（2026-08-12 主上定案 A）。**為何拆**
> （決策軌跡）：T03 已是大而複雜的閉環任務（corrections.json + prepare-nlp +
> review-nlp）；translator 消費標注有**獨立驗收面**（對齊保證契約不破、既有
> translator/orchestrator 測試不破 479+、標注注入測試 `test_translator_nlp.py`
> 獨立）——拆為 T09 讓「消費端接線」可獨立實作、獨立驗證、獨立驗收，避免 T03
> 過載（meta prd 三定案 2「> 實作移交 T09」；T03 prd requirement 3）。本設計
> 以 T03 §3.3 為基底獨立化，並補足與既有 extractor 間接通道的界線。
>
> 設計依據：`flow-diagrams.md` 圖 5（translate 吃標注，v12）+ 圖 2
> （corrections.json 契約）+ `glossary-guidelines.md` §6.4（消費鏈）+
> `08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md` §8（v12 定案 A）。

---

## REDESIGN 影響（2026-08-13）

> 主上 2026-08-13 多輪 redesign 裁示後，T04 收斂為「**per-stance 標注進
> translator + nlp_digest 失效重譯機制**」。本設計（translator 消費端）契約
> 同步更新。**SSOT = `08-10-T04-nlp-sentence-split/prd.md`「REDESIGN 定稿」段**。
> 本段為現行契約；下方 v12 語（overlay 同時套 POS+NER）標 `[DEPRECATED by
> REDESIGN（2026-08-13）]`，保留軌跡不刪。

### 對應契約（照抄 SSOT，HIGH-ENTROPY 不精減）

**契約 2：per-stance 標注（T09 落地點）**
- sidecar `segments[].{tok,pos,ner}`（runner 已產）= per-stance 標注。
- T09：overlay 後標注 render 進 translator prompt（`$nlp_annotations`）。

**契約 4：POS 修正通道 = corrections（保持 v12）**
- LLM 自動 → overlay 消費端即時純函數（refine.py:493）。
- POS **保留 from**（from-match 防錯位，Oracle #3）。

**契約 6：失效機制 = nlp_digest per stance（只 +N）**
- `nlp_digest[i] = sha256(analyzer_id + overlay後標注[i-N..i])`，
  N = config `nlp.retranslate_context_sentences`（預設 2）。
- 改 NER dict → prepare-nlp 重跑 → sidecar NER 變 → digest 變；
  改 POS corrections → overlay 變 → digest 變 → **失效範圍 = k..k+N**
  （自己 + 後 N 句；rolling context 語意：前文含改句的新譯文，前面譯句不受影響）。
- skip 判定：`target 非空 AND nlp_digest == 重算值` → 保留；不符 → 重譯窗口
  （orchestrator:1452 現行判定擴展）。
- **避免全書重翻**（主上核心約束）：只重譯失效窗口，其餘原樣。

### 本設計職責變化（REDESIGN）

- **overlay 只套 POS**：NER 修正通道 = HanLP dict_tags（契約 3），**dict_tags
  已落 sidecar**——sidecar `ner[]` 即修正後標注，**不需 overlay 套 NER**。
  `render_source_annotations` 消費 overlay 後標注 = sidecar（NER 修正後）+
  POS overlay 後。
- **接 nlp_digest（契約 6）**：
  - 每句譯文記錄 `segments[].meta.nlp_digest`（= sha256(analyzer_id +
    overlay後標注[i-N..i])，N = config `nlp.retranslate_context_sentences`）。
  - **skip 判定擴展（orchestrator:1452）**：`target 非空 AND digest==重算` →
    保留；不符 → **重譯窗口 k..k+N**。
  - orchestrator 需新輔助：載入 sidecar → POS overlay → render → 同時
    **計算該句 nlp_digest**（`_compute_nlp_digest`，用 analyzer_id + overlay
    後標注窗口）；skip/重譯窗口判定在 orchestrator 現行 skip 邏輯擴展。

### 衝突舊語標記（v12 → REDESIGN）

- **[DEPRECATED by REDESIGN（2026-08-13）]** §1 資料流之
  `apply_pos_ner_overlay(sidecar, corrections, ...)`「同時套 POS+NER」→
  overlay **只套 POS**；NER 已 dict 修正落 sidecar。
- **[DEPRECATED by REDESIGN（2026-08-13）]** §1/§2.3「segments[].tok/pos/ner
  = overlay 後確定性值」→ NER 為 dict 修正後 sidecar 值（非 overlay 產物）；
  POS 為 overlay 後值。
- **[DEPRECATED by REDESIGN（2026-08-13）]** 無 nlp_digest 記錄/比對 → 新增
  每句 `meta.nlp_digest` + skip 判定擴展（契約 6）。

---

## 1. 資料流

```
translate 流程（orchestrator._process_batch → translate_batch）：
sidecar ch{N}.nlp.json ─┬─ 無/校驗不過 ───────────────► nlp_annotations=None（原路退化）
                        └─ 有效 ─► apply_pos_ner_overlay(sidecar, corrections,
                                   threshold=config.nlp.confidence_upper)
                                   └─► segments[].tok/pos/ner（overlay 後確定性標注）
                                        └─► render_source_annotations(segments) → str
                                             └─► Translator._call_batch(nlp_annotations=...)
                                                  └─► user prompt 標注區塊 + system 規則
                                                  （僅有標注時 system 動態加規則）
```

> **v12 關鍵**：sidecar = **只讀 raw baseline**（寫入者僅 HanLP runner）；
> `apply_pos_ner_overlay` = **消費端即時純函數**（含 threshold kwarg），**不
> 落盤、不寫 sidecar**；修正 SSOT = **corrections.json**（單檔，POS+NER 帶
> kind；`refined[chapter]` 綁 source_digest）。

## 2. 模組變更

### 2.1 `trans_novel/agents/prompts.py`

- `TRANSLATOR_SYSTEM`：加規則（編號維持既有序列，見下方「規則插入」）：
  「源文 NLP 標注（tok/pos/ner）是理解輔助——專名/器官/人名/地點按標注
  辨識，避免誤譯；標注與語境衝突時以語境為準，不得機械照搬標注」。
  **> 定案（ora-1 review 2026-08-12）：system 規則僅在有標注時動態加入**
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
> ② translator 不需依賴 corrections/sidecar 資料結構（低耦合）；
> ③ prompt 注入本就是字串拼接。T03 §3.3 的 list[dict] 屬早期設計，
> T09 以 str 為準（T03 標記移交時保留原軌跡，不刪）。

- `Translator._call_batch` 加 `nlp_annotations: str | None = None`（末位、
  有預設，向後相容）；`_translate_one` / `translate_batch` 透傳。
- user prompt render 傳 `nlp_annotations=nlp_annotations or ""`；
  None/空 → 區塊省略（既有測試 byte 不變）。
- **對齊保證不破**：標注僅進 prompt 字串，不觸發等長數組/逐段兜底邏輯
  （translator.py:61-64,107-123）。

### 2.3 `trans_novel/nlp/refine.py`（T03 產物，T09 消費）

- `apply_pos_ner_overlay(sidecar, corrections, threshold=config.nlp.
  confidence_upper)`：T03 實作，T09 不重寫。**v12：此為消費端即時純函數，
  含 threshold kwarg；不落盤、不寫 sidecar**。T09 依賴其輸出
  segments[].tok/pos/ner 為 overlay 後確定性值。
- **corrections.json 是標注修正 SSOT**（T03 產物，單檔，POS+NER 帶 kind；
  `refined[chapter]` 綁 source_digest）。T09 讀 corrections（或接收 overlay
  結果），不呼叫、不測試 refine/ledger 內部——只消費 overlay 結果。

### 2.4 `trans_novel/pipeline/orchestrator.py`

- 新輔助 `_load_overlay_annotations(store, ci, chapter_obj)`（或沿用
  `_load_lexical_evidence` 模式 :372-384）：
  - `store.nlp_chapter_is_valid(ci, analyzer_id=...)` 校驗（runstore.py:304）；
  - 有效 → `load_nlp_chapter(ci)` → `apply_pos_ner_overlay(sidecar,
    corrections, threshold=config.nlp.confidence_upper)` →
    `render_source_annotations(segments)`；
  - 無效/缺檔 → None（與 extractor 退化一致）。
- `_process_batch`（:2945）：呼叫 `translate_batch` 前載入 overlay 標注，
  傳 `nlp_annotations=`（:2963 呼叫點加參數）。

### 2.5 `trans_novel/nlp/annotations.py`（新，**T09 擁有**——renderer 唯一位置）

> **定案（ora-1 review 2026-08-12）**：`render_source_annotations` 由 T09
> 新增於 `trans_novel/nlp/annotations.py`，為 translator 標注 renderer 的
> 唯一位置；不併入 T03 refine.py（T03 專注 corrections/refine/overlay 核心，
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
| translator 直接（T09）| sidecar + **corrections overlay** | Translator._call_batch | 新 render_source_annotations |

- 兩通道並存、各自來源/消費端明確；T09 **不修改** extractor.py /
  `render_nlp_annotations` / `_load_lexical_evidence`。
- glossary.db 仍是 SSOT；**corrections.json 是修正 SSOT**（T03 契約，T09
  不觸）；overlay 是消費端即時純函數不落盤。
- sidecar V1 schema 不遷移（**sidecar = 只讀 raw，寫入者僅 HanLP runner**；
  confidence/provenance 留 corrections，runstore `nlp_chapter_is_valid` 嚴驗
  :304-338）。

## 4. 向後相容 / 回滾

- `nlp_annotations=None` → prompt 與現況 byte 相同 → 既有 translator /
  orchestrator 測試不破（479+）。
- 回滾：呼叫點不傳參即恢復現行為（參數有預設）。
- 無 DB schema 變更、無 migrate、無破壞性操作。

## 5. 風險

- **overlay 依賴 T03**：T09 消費 `apply_pos_ner_overlay`（含 threshold
  kwarg），需 T03 完成後 overlay 才有實作——T09 與 T03 的依賴順序寫入
  implement.md（不靠 task 樹位置）。T09 可先以「未 overlay 的 sidecar 原始
  標注」跑通管線測試，再等 T03 overlay 後做整合驗證。
- **prompt 長度**：標注壓縮格式控制篇幅（每段一行）；長章標注量大時
  不超過 token 預算（設計目標：章級數 KB 級）。
- **標注與語境衝突**：system 規則明示語境優先，避免 LLM 機械照搬標注。
- **載體命名混淆**：早期設計曾寫 pos.json/ner.json 雙檔；**v12 定為
  corrections.json 單檔**（主上「why so many json」），T09 不得再拆回雙檔。

## 6. v12 決策軌跡（補充）

- **主上定案 B（translator 直接吃）**：「Yes, I want translator to reference
  or 直接吃 nlp」——不走 glossary 間接通道，overlay 後標注進 translator
  prompt。
- **主上定案 A（載體合一）**：pos.json/ner.json 雙檔 → corrections.json 單檔
  （POS+NER 靠 kind）；sidecar = 只讀 raw（HanLP runner 唯一寫入者）；overlay
  = 消費端即時純函數不落盤。
- **主上定案 A（拆分移交）**：T03 §3.3 → **T09 獨立可驗證交付單元**（2026-08-12）。
  原因：translator 消費標注有獨立驗收面（對齊保證契約不破 / 既有測試 479+ 不破 /
  `test_translator_nlp.py` 標注注入測試獨立）；T03 已是大而複雜閉環任務，並入
  translator 消費會過載，拆出讓消費端接線可獨立實作/驗證/驗收（見檔頭 + prd 決策軌跡）。
- **Oracle P1-2**：`refined[chapter]` 綁 source_digest（kinds + digest 全匹配
  才視為已 refined）——T09 讀 corrections 時若 overlay 依此判斷需知曉。
- **P1-1**：NER label space = msra span label（PERSON/ORGANIZATION 等），禁
  BIO token tag；from 必填。
