# PRD — T05 sidecar 契約簡化（schema_version/source_lang 移除 + index 同構）【已落地 2026-08-13】

> Task: `08-13-T05-sidecar-contract`。父任務：`08-11-prepare-nlp-loop`（meta）。
> 契約 SSOT：`.trellis/spec/backend/flow-diagrams.md`「附：已定型 sidecar 契約」
> 段（:234-264，已含 T05 標記）。
>
> **版本狀態（2026-08-13）：v1 LANDED（code 完成、tests 全綠）**。本檔為
> **high-entropy 決策軌跡**，不是執行清單——寫出主上為什麼下這四項裁示、
> 否決了什麼、代價是什麼，讓未來 AI 可以重演主上思考，而非只看結論
> （主上明令：「You always summary my context into low entropy text. you bad
> always.」——見 §0.2）。

---

## REDESIGN 影響（2026-08-13）

> SSOT：`08-10-T04-nlp-sentence-split/prd.md`「REDESIGN 定稿」段。T04 經主上
> 多輪 redesign 裁示收斂為「**per-stance 標注進 translator + nlp_digest 失效
> 重譯機制**」，取代 v1「EOS 句界投影」定位。本段標記 REDESIGN 對本任務
> （sidecar 契約）的影響，避免未來 AI 誤讀。

### 結論一：sidecar 契約不受 nlp_digest 影響

- REDESIGN 契約 6：`nlp_digest` 寫在 **chapters `segments[].meta.nlp_digest`**
  （**譯文側戳記**），**不是 nlp sidecar**——與本任務的 sidecar 同構/欄位契約
  正交，不新增 sidecar 欄位、不破壞同構、不觸發重標註。
- **Rerun 不影響硬約束仍成立**：`nlp_digest` 不參與 `nlp_chapter_is_valid` 校驗
  （runstore.py:311-348 只查 source_digest + analyzer_id，那是**譯文側**的失效
  判定，不在 sidecar 校驗路徑）——REDESIGN 對本任務「含舊欄位仍判有效、不重跑」
  無任何影響。

### 結論二：NER dict_tags 注入 = runner 內部行為，sidecar「寫入者僅 HanLP runner」仍成立

- REDESIGN 契約 3：NER 修正通道 = HanLP dict_tags（**全走，無 kind/from**），
  手動白名單 + corrections 自動生成合流注入 MTL pipe 的 ner task
  （`pipe.tasks["ner/..."].dict_tags`）；注入時機 = prepare-nlp 重跑；sidecar
  落 dict 修正後標注、**寫入者仍僅 HanLP runner**。
- 關鍵：dict_tags 是 runner **載 pipe 時注入**，不是外部寫 sidecar → 本任務
  sidecar「寫入者僅 HanLP runner」硬約束**仍成立、不破**。
- **無 NER overlay**：契約 3 明定「NER 修正不需 overlay（dict_tags 已落
  sidecar）」→ 本檔若有「NER overlay 寫 sidecar」語意，一律視為
  **[DEPRECATED by REDESIGN（2026-08-13）]**。
- POS overlay（契約 4）保持 v12：overlay 消費端即時純函數（refine.py:493）——
  本任務消費端「corrections overlay」契約對 **POS** 仍有效，未被 REDESIGN 移除。

### 結論三：corrections 結構（契約 5）kind → pos/ner_dict_tags 頂層 key

- corrections 頂層由 `kind` 改為 `pos` + `ner_dict_tags`（主上裁示 B）。
- 對本任務：corrections 消費端以 index 值配對（§4）**不變**；但既有警示「sidecar
  的 schema_version（LEDGER_SCHEMA_VERSION）與 corrections 無關」需對齊——
  corrections 頂層 key 已由 kind 改為 pos/ner_dict_tags，未來讀 corrections
  結構者不得再以 kind 欄位判讀。

### REDESIGN 相關契約全文（照抄 SSOT「REDESIGN 定稿」段，high-entropy 保留）

**契約 2（per-stance 標注）**：
> - sidecar `segments[].{tok,pos,ner}`（runner 已產）= per-stance 標注。
> - T09：overlay 後標注 render 進 translator prompt（`$nlp_annotations`）。

**契約 3（NER 修正通道 = HanLP dict_tags 全走）**：
> - 手動白名單 + corrections 自動生成，合流注入 MTL pipe 的 ner task
>   （`pipe.tasks["ner/..."].dict_tags = {...}`；本地 source 實錘：
>   `multi_task_learning.py:111` tasks dict、`tag_ner.py:110` dict_tags）。
> - key = N-gram tuple（**2 prefix + target** 或 **target + 2 suffix**，主上定案）；
>   value = 與 key 等長 BMESO tuple（官方 ner_stl.ipynb 實錘：
>   `{('名字', '叫', '金华'): ('O', 'O', 'S-PERSON')}`）。
> - **無 kind、無 from**（dict_tags 純覆寫，longest-prefix-matching，tagger.py:185-191）。
> - 注入時機 = **prepare-nlp 重跑時**（sidecar 落 dict 修正後標注；寫入者仍僅
>   HanLP runner，sidecar 契約不破）。
> - NER 修正不需 overlay（dict_tags 已落 sidecar）。

**契約 5（corrections 結構）**：
> - `pos` = POS 修正條目（overlay 消費）；`ner_dict_tags` = LLM 自動生成的 NER
>   dict_tags（prepare-nlp 注入）；手動白名單另存（同 dict_tags 形狀）。
> - **kind 欄位移除**（頂層 key 當 hint）。

**契約 6（失效機制 = nlp_digest per stance，N = 前文譯文窗口）[2026-08-13 主上裁示更新]**：
> - `nlp_digest[i] = sha256(analyzer_id + overlay後標注[i-N..i])`，N = config
>   `pipeline.rolling_context_segments`（既有 config，預設 6；**不新增
>   retranslate_context_sentences**，主上裁示 2026-08-13）。
> - 改 NER dict → analyzer_id dict 段變 → sidecar 重標註 → NER 變 → digest 變；
>   改 POS corrections → overlay 變 → digest 變 → **失效範圍 = k..k+N**。
> - skip 判定：`target 非空 AND nlp_digest == 重算值` → 保留；不符 → 重譯窗口
>   （orchestrator:1452 現行判定擴展）。
> - **避免全書重翻**（主上核心約束）。
>
> **出處（high-entropy，勿精減）**：N 窗口三階段演進（-N..+N → 只 +N →
> `pipeline.rolling_context_segments`）+「翻譯輸入戳記」裁示，見 master-quotes.md
> §7/§8（0813_1708 §1.5 + 0813_1808 §1 裁示 2/3）。對本任務：nlp_digest 在
> **譯文側**（chapters meta），不進 nlp sidecar → 與 T05 sidecar 契約正交、不新增
> sidecar 欄位（見「結論一」）。

**REDESIGN 影響面（T03/T05 相關行）**：
> - T03/T05：corrections 結構 `kind` → `pos`/`ner_dict_tags` 頂層 key；NER 移出 overlay。

### 本任務職責變化

- **不新增工作**：sidecar 同構/欄位契約（四項裁示）**原樣保留**，REDESIGN 未改
  sidecar schema；nlp_digest 在譯文側，與 sidecar 無關。
- **需對齊**：任何「NER overlay」語意 → DEPRECATED；corrections 頂層 key 讀法
  更新為 pos/ner_dict_tags；未來新消費端仍以 index 值配對（含 translate 吃
  per-stance 標注，T09 落地點——T05 同構契約是它的前置）。

---

## 0. 主上原話（決策依據，勿再犯）

### 0.1 本任務的四項裁示（2026-08-13，sidecar 契約簡化）

主上針對 sidecar `nlp/ch{N}.nlp.json` 的兩個零讀者欄位 + 一個結構不一致，
連下四項裁示：

1. **移除 `schema_version`** —— 主上原話：
   > **「不要 json schema version」**

   sidecar 的輸出契約版本欄位，在 v12 已定「V1 不遷移」（confidence/
   provenance 留 corrections）之後就沒有讀者了。**主上要的是最小檔案、只留
   有讀者的欄位**；schema version 是「以防萬一」的防禦性欄位，違反 YAGNI。

2. **移除 `source_lang`** —— 零讀者，與 `analyzer_id` 隱含重複（分析器身分
   `"<mtl>"` / `"<mtl>|eos:<eos_model>"` 已含語言資訊；T04 複合格式更明確）。
   主上裁示移除，**不因移除觸發既有檔重跑**（Rerun 不影響，硬約束）。

3. **index 全系統一致** —— 主上原話：
   > **「index 系統要全系統一致」**

   runner 原本遍歷 `chapter.text_segments`（非空子集）產 sidecar segments，
   過濾後數組位置 ≠ `segment.index` 值——消費端若用數組位置配對會錯位。
   主上要求 sidecar segments 與 chapter JSON segments **同構**（同長、同序、
   同 index），消費端一律以 **index 值** 配對、**禁用數組位置**。

4. **lexical_evidence 定位** —— 保留為 glossary 參考（extractor 專用通道，
   orchestrator.py:1596-1598）；**非 translator 參考**。零 code 變更預期，
   除非發現被 translator 路徑誤用（審查後確認無誤用，未動）。

### 0.2 為什麼本檔要寫成 high-entropy（主上對 AI 的批評）

> **「You always summary my context into low entropy text. you bad always.」**
> **「你應該改寫並擴展我的 context，變成 high entropy context」**

過去 AI 把主上決策 context 壓成「執行清單 / 一行契約」，讀者看不到主上原話、
為什麼、被否決選項、代價 → 未來 AI 偏離意圖。**修復原則：文件是意圖的載體，
寫出決策完整推理鏈。**

### 0.3 本任務的價值座標（繼承 T03，主上原話，master-quotes §1 逐字全文）

> **「HanLP 跑一次很貴（模型推斷）=> no true。LLM 跑才貴。為什麼我要引入
> nlp，就是他很快，還比較好。fuck you」**
>
> **「nlp，就是很快，還比較好，但又沒有那麼好 60 分而已。重新設計一次。
> 以 nlp 為主，LLM auto fix 為輔。NLP 初稿一點都不重要。LLM REVIEW 修過才
> 80 分，我還能續修才重要，才 100 分。」**
>
> **「我高估了機器的品質」**

——**價值排序：NLP(60) < LLM auto-fix(80) < 主上續修(100)**。raw 不是資產、
重跑便宜（HanLP 本地快）；貴的是 LLM（cloud）。這決定了本任務的每個「動與
不動」：**能不動就不動，因為任何觸發重標註的變更都是浪費（重跑本身便宜，
但會抹掉既有 corrections 對應的 sidecar 位置語意）**。

---

## 1. Why（第一性）——三個問題，各自為什麼是問題

sidecar `nlp/ch{N}.nlp.json` 有兩個零讀者欄位 + 一個結構不一致：

| # | 問題 | 為什麼是問題（第一性） |
|---|---|---|
| 1 | `schema_version` 存在但零讀者 | v12 已定「V1 不遷移」（confidence/provenance 留 corrections）；v9 曾維持「V1 不遷移」的記錄就是靠「不要 schema version」取代。**防禦性欄位在「永不遷移」的契約下是死重**——主上裁示移除。 |
| 2 | `source_lang` 存在但零讀者 | 分析器身分已含語言（`analyzer_id` = 模型註冊名，zh/ja 模型不同名）；欄位重複，讀者為零。移除。 |
| 3 | **index 不一致** | runner 遍歷 `chapter.text_segments`（非空子集）產 sidecar segments，過濾後數組位置 ≠ `segment.index` 值。**任何用數組位置配對的消費端都會錯位**——「index 系統要全系統一致」就是要消滅這個錯位根源。 |

---

## 2. 決策軌跡：選了什麼、否決了什麼、為什麼、代價

### 2.1 選項對照表（本任務的關鍵決策）

| 決策 | 選了什麼 | 否決了什麼 | 否決理由 / 代價 |
|---|---|---|---|
| schema_version | **移除**（runner 不寫、validator 不查） | 保留「以防萬一」 | 主上「不要 json schema version」；v12 已定 V1 不遷移，保留 = 死重。代價：未來若真要版本遷移，需重新引入——但這是假設中的未來需求（YAGNI） |
| source_lang | **移除**（runner 不寫） | 保留 | 零讀者 + 與 analyzer_id 重複。代價：無（零讀者 = 零影響） |
| sidecar segments 來源 | **`chapter.segments` 全量**（含空段） | `chapter.text_segments`（非空子集，現況） | 過濾後數組位置 ≠ index 值 → 消費端數組配對錯位。代價：sidecar 檔案略增（空段條目）、消費端必須改以 index 值配對 |
| 空段處理 | **空段也產條目**（tok/pos/ner 空、sentences 缺省） | 跳過空段（省空間） | 跳過即破壞同構（同長同序同 index）——省那一點空間換來整個配對契約崩潰，不划算 |
| digest payload | **不動**（逐 byte 不變） | 隨同構調整 digest | digest 只做「源文變更偵測」；改 = 既有 sidecar 全部失效 → **全書重標註**（違反 Rerun 不影響硬約束）。見 §3 對抗性審查 |
| corrections.json 的 schema_version（LEDGER_SCHEMA_VERSION） | **不動** | 一起移除 | **主上裁示僅針對 sidecar**；corrections.json 是主上人工續修入口（P1-5 嚴格校驗），兩者語意不同——sidecar 是 raw 衍生可棄，corrections 是修正 SSOT 不可損 |

### 2.2 為什麼「能不動就不動」（本任務的沉默原則）

本任務是**契約簡化落地**，不是新能力。所有變更都必須回答：**這會讓既有
sidecar 失效、觸發重標註嗎？**——會，就是違約（Rerun 不影響）；不會，才
准動。這個原則直接來自 §0.3 價值座標：raw 重跑便宜，但**無意義的重跑是
對 LLM（cloud）費用的浪費**（corrections 一旦與新 sidecar 錯位，refine 層
冪等被 digest 變化打破 → LLM refine 重跑）。

---

## 3. 對抗性論證（index 同構的連帶語意審查——本任務唯一非機械變更點）

改遍歷全量 `chapter.segments` 後，三處依 **text_segments 過濾後序** 的位置
語意是否被破壞——設計階段逐一審查（design.md §2），落地時以測試釘住：

| 位置 | 語意 | 改全量後 | 處置（結論） |
|---|---|---|---|
| `source_chapter_digest` payload（runstore.py:37-52） | `(chapter.index, text_index, segment.index, segment.source)`，text_index = enumerate(text_segments) 位置 | segment.index 值不變、source 不變；text_index 是過濾後序，與 segment 一一對應 | **不動**——digest 對同一章逐 byte 不變，既有 sidecar 不失效、不重跑。**改 digest = 全書重標註，違反 Rerun 不影響，是錯誤的「順手」。** |
| `refine.py:98-137` text_index 注入 | sidecar segments 依 text_segments 順序產出，注入 text_index（過濾後序） | sidecar segments 變全量——**text_index 語意必須維持「text_segments 過濾後序」**（occurrences 四元定位用），不能隨 index 值 | **改為依 segment.index 值查 text_segments 序**（`annotate_text_indices`，refine.py:98-123）——已落地，測試釘住 |
| `ledger.py:28` occurrences 定位 | chapter/text_index/segment_index/token 四元；text_index = text_segments 過濾後序 | 同上 | **消費端（cli.py:602-605 refine 路徑）以 index 值查 text_segments 序**——已落地；ledger 儲存語意不變 |

**結論（已驗證）**：digest 不動；refine/cli 的 text_index 注入**原本就該以
index 值查序**，改全量後這個需求變成強制——這是本任務唯一的非機械變更點，
以 `TestSidecarContractT05`（tests/test_nlp.py:915-993）釘住。

---

## 4. 契約細節（四項裁示的完整語意）

1. **移除 `schema_version`**：runner 不再寫（runner.py:337-380）；`nlp_chapter_is_valid`
   不再查（runstore.py:311-348，校驗 = source_digest + analyzer_id 兩項）；
   `NLP_SCHEMA_VERSION` 常數（runstore.py:34 原）無其他讀者 → 一併刪除。
   **Rerun 不影響**：含/缺該欄位的既有檔一律仍判有效，不觸發重跑
   （測試：test_nlp.py:79-119 `test_nlp_chapter_is_valid`——含 schema_version/
   source_lang 舊檔 → valid；schema_version=999 也 → valid）。
2. **移除 `source_lang`**：runner 不再寫；不因移除觸發既有檔重跑。
3. **index 全系統一致**：runner 改遍歷 `chapter.segments` 全量（runner.py:362-369），
   sidecar segments 與 chapter JSON segments 同構（同長、同序、同 index）；
   消費端配對一律用 index 值、禁用數組位置。
4. **lexical_evidence 定位**：保留為 glossary 參考（extractor 專用通道）；
   審查確認 translator 路徑未誤用 → 零 code 變更。

### 4.5 sidecar 現行欄位 + analyzer_id 複合四格式（2026-08-13，REDESIGN 對齊）

**現行 sidecar 欄位（T05 落地後，勿把 schema_version/source_lang 寫回）**：

| 欄位 | 語意 |
|---|---|
| `source_digest` | 源文變更偵測（runstore.py:34-49，逐 byte 穩定） |
| `analyzer_id` | 分析器身分軸（**複合格式，見下**） |
| `segments`（+ 可選 `sentences`）/ `lexical_evidence` | 逐段 tok/pos/ner + 章級聚合 |
| ~~`schema_version`~~ | **已移除（主上「不要 json schema version」）** |
| ~~`source_lang`~~ | **已移除（零讀者，與 analyzer_id 隱含重複）** |

**analyzer_id 複合四格式（REDESIGN 契約 3 + 契約 7 對齊，勿只留一版）**：

`analyzer_id` 從「單一模型註冊名」擴展為**複合身分**，四種格式代表四種分析器
配置狀態——**任何一個分析器維度變 → analyzer_id 變 → `nlp_chapter_is_valid`
判無效重跑**（失效語意的唯一軸）：

| # | 格式 | 配置狀態 | 何時出現 |
|---|---|---|---|
| ① | `"<mtl>"` | MTL 模型，EOS 停用、dict 空 | 最基礎；無 EOS、無 NER 修正 |
| ② | `"<mtl>|eos:<eos_model>"` | EOS 啟用 | T04 契約 7：EOS 開/關/換模型 → 此段變 |
| ③ | `"<mtl>|dict:<dict_identity>"` | NER dict 非空 | T04 契約 3 A 案：dict 變 → 此段變 |
| ④ | `"<mtl>|eos:<eos_model>|dict:<dict_identity>"` | EOS + NER dict 並存 | 兩維度都變 → 任一失效 |

> **向後相容關鍵（勿違背）**：空 dict → `dict:` 段**缺省**（byte 相同）；EOS 停用
> → `eos:` 段缺省（byte 相同）——① 是 ②/③/④ 的「全缺省」形式，舊 sidecar 的
> `analyzer_id` 若不含這些段，與① byte 相同 → **不因此失效**（Rerun 不影響，
> 與本任務 §2.2 沉默原則同源）。

- **dict identity** = hash(手動白名單 + corrections `ner_dict_tags` revision/內容)，
  **由 T06 注入端計算**（T04 契約 3），runner `analyzer_id_for` 納入。**空 dict →
  analyzer_id 與現況 byte 相同**（既有 sidecar 不失效）。
- **對本任務的意義**：T05 只移除 `source_lang`（其語言資訊由 analyzer_id 複合段
  隱含承載）；analyzer_id 本身變為複合身分屬 **T04/T06 職責**，本任務不新增 sidecar
  欄位、不重構 analyzer_id 結構——只須在 spec/警示中明載「analyzer_id 是複合身分，
  含 eos/dict 段，勿當回單一模型名」。

---

## 5. 代價與風險

| 風險 | 緩解 | 回滾 |
|---|---|---|
| 改全量後 refine/ledger text_index 錯位 | §3 審查 + `annotate_text_indices` 以 index 值查序 + 釘住測試 | 重跑 prepare-nlp（raw 非資產） |
| 空段破壞同構 | §4.3 空段守則 + 測試（test_nlp.py:981-993） | 重跑 prepare-nlp |
| digest 誤改觸發全書重跑 | §3 結論：digest 不動 + 測試驗證 digest 對同一章 byte 不變（test_nlp.py:966-967） | 無（不動即無風險） |
| 既有測試斷言舊欄位 | 更新測試為新契約（test_nlp.py:959-964 新斷言） | — |

**沉默代價**：sidecar 檔案因空段條目而略增（每空段多一條 tok/pos/ner 空 +
無 sentences 的條目）——這是維持同構的必要成本，不是浪費。

---

## 6. 警示（給未來 AI，勿重蹈）

- **不要恢復 sidecar 的 `schema_version` / `source_lang`**——零讀者，主上
  明令移除；任何人「順手加回」都是違約（尤其 schema_version：主上原話
  「不要 json schema version」）。
- **勿把 `analyzer_id` 當回單一模型名**——T04/T06 後它是**複合身分**
  （四狀態：`"<mtl>"` / +`eos:` / +`dict:` / 並存，見 §4.5）。任何消費端
  校驗 analyzer_id 失效語意時，必須辨識 eos/dict 段；EOS 開關或 NER dict 變
  → analyzer_id 變 → sidecar 判無效重跑。但**複合身分本身的實作屬 T04/T06**，
  T05 只移除 source_lang，不重構 analyzer_id。
- **不要「順手」改 digest payload**——digest 逐 byte 不變是硬契約；改 =
  全書重標註 + LLM refine 重跑（貴），違反 Rerun 不影響。
- **消費端配對一律用 index 值，禁用數組位置**——過濾空段後數組位置 ≠
  index 值；這是 index 同構契約的執行面，新消費端（translate/extractor/
  corrections overlay）都要遵守。
- **corrections.json 的 schema_version（LEDGER_SCHEMA_VERSION）與 sidecar
  無關**——主上裁示僅針對 sidecar；ledger 是人工續修入口，P1-5 嚴格校驗
  必須保留。
- **先讀 code 再問**：`annotate_text_indices`（refine.py:98-123）已經是以
  index 值查序的實作範本；新 code 沿用此模式，不要另發明定位方式。

---

## 7. Acceptance Criteria（**已達成 2026-08-13**）

- [x] sidecar 不再寫 `schema_version` / `source_lang`（runner.py:337-380；
      測試 test_nlp.py:959-964 `test_sidecar_without_schema_version_and_source_lang`）
- [x] `nlp_chapter_is_valid` 校驗 = source_digest + analyzer_id 兩項；含舊欄位
      的檔仍判有效（不重跑）（runstore.py:311-348；測試 test_nlp.py:79-119）
- [x] sidecar segments 與 chapter JSON segments 同構（index 值一一對應）；
      消費端用 index 值配對（runner.py:362-369；測試 test_nlp.py:969-979
      `test_sidecar_segments_isomorphic_with_chapter`）
- [x] digest/refine/ledger 語意經對抗性審查：該動的動（refine text_index
      注入改 index 值查序）、不該動的不動（digest / ledger 儲存語意）
- [x] `uv run pytest tests/test_nlp.py -x -q` 全綠（**實測 47 passed, 0.24s**）
- [x] `uv run ruff check trans_novel/ tests/` 全綠（**實測 All checks passed**）
- [x] corrections.json / ledger / overlay 測試不破（**實測全套件
      602 passed, 1 skipped**）

---

## 8. 依賴

- 契約上游：`r18-resume-nlp`（T01）sidecar 契約 [定]——本任務在其上演進。
- 無阻塞依賴；與 T04（EOS 句界投影）同批次落地，共享 runner.py/runstore.py。
- 落地後 spec 校準（Phase 3.3）：flow-diagrams.md T05 標記 `[設]` → `[定]`
  （含實際落地行號）；glossary-guidelines.md 同步。
