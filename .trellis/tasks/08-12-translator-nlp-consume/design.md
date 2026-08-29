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

**契約 2：per-stance 標注（T09 落地點）[2026-08-13 主上重申]**

> **主上原話（一字不改，含錯拼——標注用途的唯一依據）**：
> 「我再重申一次，TOK / POS / NER 的 per santance output 要跟 source santance
> 一起餵給 LLM translator，以增進翻譯正確率」
> [出處：master-quotes.md §3，HANDOFF_0813_1708 §1.2]

- sidecar `segments[].{tok,pos,ner}`（runner 已產）= per-stance 標注。
- T09：overlay 後標注 render 進 translator prompt（`$nlp_annotations`）。
- **Why（標注是拿來喂 LLM 的，不是存檔）**：主上「再重申一次」的是用途——
  per-stance 標注要**跟 source 一起餵給 LLM translator**，目的是「增進翻譯正確率」。
  標注不是設計來展示/存檔的資料；**任何「標注產出但 translator 不消費」的設計
  都是沒用的**。本設計所有 render 決策（str 而非 list[dict]）都以此為地基。

**契約 4：POS 修正通道 = corrections（保持 v12）**
- LLM 自動 → overlay 消費端即時純函數（refine.py:493）。
- POS **保留 from**（from-match 防錯位，Oracle #3）。

**契約 6：失效機制 = nlp_digest per stance（翻譯輸入戳記，N = 前文譯文窗口）[2026-08-13 主上裁示更新]**

**N 值演進鏈（三階段裁示，勿只留最新版）**：① 初議 -N..+N → ② 改議只 +N
（digest[i] 蓋 [i-N..i]）→ ③ 定案直接用 `pipeline.rolling_context_segments`
（主上裁示 2：「No `retranslate_context_sentences` config, use
`rolling_context_segments` config instead」，master-quotes §8，0813_1808 §1）。
③ 的因果：舊 N=2（新增 key）< 前文譯文窗口 6 → k+3..k+6 是舊語境譯文卻保留 →
語境不閉合；用既有 `pipeline.rolling_context_segments` → digest 窗口與 translator
前文譯文窗口同一個 N → 語境閉合，不需新增 config key。**nlp_digest = 翻譯輸入
戳記**（主上裁示 3，master-quotes §8）：digest 蓋「該句翻譯時 LLM 實際看到的
輸入」。

- `nlp_digest[i] = sha256(analyzer_id + overlay後標注[i-N..i])`，
  N = config **`pipeline.rolling_context_segments`**（既有 config，預設 6；
  **不新增 `nlp.retranslate_context_sentences`**，主上裁示 2026-08-13）。
  **nlp_digest = 翻譯輸入戳記**：digest 蓋「該句翻譯時 LLM 實際看到的輸入」
  （analyzer_id + overlay 後標注窗口），窗口 = 前文譯文窗口 → 語境閉合。
- 改 NER dict → **analyzer_id 的 dict 段變（契約 3）→ sidecar 重標註 → NER 變
  → digest 變**；改 POS corrections → overlay 變 → digest 變 → **失效範圍 =
  k..k+N**（自己 + 後 N 句；前文譯文含改句的新譯文，前面譯句不受影響）。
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
    overlay後標注[i-N..i])，N = config `pipeline.rolling_context_segments`，
    **不新增 retranslate_context_sentences**，主上裁示 2026-08-13）。
  - **skip 判定擴展（orchestrator:1452）**：`target 非空 AND digest==重算` →
    保留；不符 → **重譯窗口 k..k+N**。
  - **機制本體（`nlp_digest_for` 純函數 / skip 判定 / meta 寫入 / 測試）
    = T04 owns**（T04 implement.md Step 2/3/4/5）；本設計不再自建
    `_compute_nlp_digest`。orchestrator 翻譯流程**呼叫 T04 交付的機制**
    （載入 sidecar → POS overlay → render → 同時用 T04 函數算 digest）；
    skip/重譯窗口判定在 orchestrator 現行 skip 邏輯擴展。
  - **舊 chapters 無 digest → 失效重譯一次遷移（2026-08-13 審查補注）**：
    本機制首次落地後，既有已譯 chapter 的 `segments[].meta.nlp_digest` 缺省
    （REDESIGN 前無此欄位）。skip 判定 `nlp_digest == 重算值` 對缺 digest 者
    不成立 → 依判定**重譯**——這是**一次性遷移成本**，屬機制該有的行為（舊譯文
    翻譯時無「翻譯輸入戳記」可對齊，無法證明輸入未變）。語意上「舊檔無 digest
    → 失效」必須明載，避免未來 AI 誤把全量重譯一次當 bug；是否全量觸發 / 提供
    抑制，見 implement 遷移注記。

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

> ⚠️ **歷史語（v12 時期）**：本段資料流以 `apply_pos_ner_overlay` 套 POS+NER
> 描述標注產出。**現行**：NER 修正走 HanLP dict_tags 通道（T06 注入 → sidecar
> 落修正後標注），**無 NER overlay**；overlay 僅 POS（refine.py:493）。本段
> 不得作現行實作依據——現行以「REDESIGN 影響 / 本設計職責變化」段為準。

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

> ⚠️ **歷史語（v12 時期）**：本段以 `apply_pos_ner_overlay` 套 POS+NER、輸出
> segments[].tok/pos/ner 為「overlay 後確定性值」描述。**現行**：NER 修正走
> HanLP dict_tags 通道（T06 注入 → sidecar 落修正後標注），**無 NER overlay**；
> overlay 僅 POS（refine.py:493）；sidecar ner[] 即修正後標注。本段不得作現行
> 實作依據——現行以「REDESIGN 影響 / 本設計職責變化」段為準。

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
