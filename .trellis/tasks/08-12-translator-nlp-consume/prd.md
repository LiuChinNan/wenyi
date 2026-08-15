# PRD — translator 直接吃 nlp 標注（nlp_annotations 管線，v12 同步）

> **版本狀態（2026-08-12）：v12 CURRENT**。本任務主體已是 v12 精神（overlay
> 即時、None 退化），本版同步修正載體命名（pos.json/ner.json → **corrections
> .json 單檔**）+ overlay 新簽名（含 threshold kwarg）+ refined 綁 source_digest
> 提及，並補 v12 決策軌跡引用。
>
> 設計依據：`flow-diagrams.md` 圖 5（translate 吃標注，v12）+ 圖 2
> （corrections.json 契約）+ `glossary-guidelines.md` §6.4（消費鏈）+
> `08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md` §8（v12）。

---

## REDESIGN 影響（2026-08-13）

> 主上 2026-08-13 多輪 redesign 裁示後，T04 收斂為「**per-stance 標注進
> translator + nlp_digest 失效重譯機制**」。本任務（translator 消費端）契約
> 同步更新，為 7 契約中**核心消費端**。**SSOT = `08-10-T04-nlp-sentence-split/
> prd.md`「REDESIGN 定稿」段**。本段為現行契約；下方 v12 語（overlay 同時套
> POS+NER）標 `[DEPRECATED by REDESIGN（2026-08-13）]`，保留軌跡不刪。

### 本任務對應契約（照抄 SSOT，HIGH-ENTROPY 不精減）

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
  都是沒用的**（這正是主上引爆點場景的反面：譯錯 → 改標注 → 重譯——translator
  必須真的吃到標注，改標注才對譯文有意義）。
- **本任務為何存在**：translator 消費標注 = T09 的唯一落地點；若只改 T04（側車
  產標注）不改 T09（接進 translator），主上改標注仍不影響譯文，等於沒修。

**契約 4：POS 修正通道 = corrections（保持 v12）**
- LLM 自動 → overlay 消費端即時純函數（refine.py:493）。
- POS **保留 from**（from-match 防錯位，Oracle #3）。

**契約 6：失效機制 = nlp_digest per stance（翻譯輸入戳記，N = 前文譯文窗口）[2026-08-13 主上裁示更新]**

**N 值演進鏈（三階段裁示，勿只留最新版——本契約最高熵決策）**：

| 階段 | 裁示 | 出處 |
|---|---|---|
| ① 初議 | 「yes nlp_digest should include -N + target_stance + +N stances NLP output?」 | master-quotes §7，0813_1708 §1.5 |
| ② 改議 | 「2. Yes, but I changed my mind, only +N, no -N.」——digest[i] 只蓋 [i-N..i]（前文含改句新譯文，前面譯句不受影響） | master-quotes §7，0813_1708 §1.5 |
| ③ 定案 | 「2. No `retranslate_context_sentences` config, use `rolling_context_segments` config instead」——N 直接用既有 `pipeline.rolling_context_segments`（預設 6），不新增 key | master-quotes §8 裁示 2，0813_1808 §1 |

**③ 的完整因果（審查發現 → 裁示）**：舊契約 N = 新增 `nlp.retranslate_context_sentences`
（預設 2）——但審查發現 N=2 < 前文譯文窗口 6（config.py:139 `PipelineConfig`
`rolling_context_segments: int = 6`）→ k+3..k+6 是「舊語境下的譯文」卻被保留 →
語境不閉合。主上裁示 2：N 直接用 `pipeline.rolling_context_segments` → digest 窗口
與 translator 前文譯文窗口**同一個 N** → 語境閉合，不需新增任何 config key。

- `nlp_digest[i] = sha256(analyzer_id + overlay後標注[i-N..i])`，
  N = config **`pipeline.rolling_context_segments`**（既有 config，預設 6；
  **不新增 `nlp.retranslate_context_sentences`**，主上裁示 2026-08-13）。
  **nlp_digest = 翻譯輸入戳記**（主上裁示 3：「3. Fix and make sure nlp_digest
  是「翻譯輸入戳記」 in upcoming tasks」，master-quotes §8）：digest 蓋「該句
  翻譯時 LLM 實際看到的輸入」（analyzer_id + overlay 後標注窗口），窗口 = 前文
  譯文窗口 → 語境閉合。
- 改 NER dict → **analyzer_id 的 dict 段變（契約 3）→ sidecar 重標註 → NER 變
  → digest 變**；改 POS corrections → overlay 變 → digest 變 → **失效範圍 =
  k..k+N**（自己 + 後 N 句；前文譯文含改句的新譯文，前面譯句不受影響）。
- skip 判定：`target 非空 AND nlp_digest == 重算值` → 保留；不符 → 重譯窗口
  （orchestrator:1452 現行判定擴展）。
- **避免全書重翻**（主上核心約束）：只重譯失效窗口，其餘原樣。

> 主上原話（引爆點，一字不改——勿正規化拼寫）：「等等，我不懂 ja，所以我只能
> 看譯出來的 zh_TW 對照上下文，猜測是不是譯錯了。所以回來修正 ner，來重跑整個
> PIPELINE。當然要重譯。改了斷句，不重譯，如何 apply new NER & new zh_TW OUTPUT?」
> 「當然，要避免全書重翻，但是要確保修正 ner 後有改斷句的 chapter 要重譯吧」
> 「我再重申一次，TOK / POS / NER 的 per santance output 要跟 source santance
> 一起餵給 LLM translator，以增進翻譯正確率」。

### 本任務職責變化（REDESIGN）——★ translator 吃 sidecar + nlp_digest

- ★ **translator 吃 sidecar（NER 已 dict 修正，不再需要 NER overlay）+ POS
  overlay**：
  - REDESIGN 後 NER 修正通道 = HanLP dict_tags（契約 3），**dict_tags 已落
    sidecar**——sidecar 的 `ner[]` 即為修正後標注，**不需要 overlay 套 NER**。
  - overlay 只套 **POS**（契約 4，corrections `pos` 條目，refine.py:493）。
  - `$nlp_annotations` render 來源 = **sidecar（NER dict 修正後）+ POS overlay
    後**的標注。
- **接 nlp_digest（契約 6）**：
  - 每句譯文記錄 `segments[].meta.nlp_digest`（= sha256(analyzer_id +
    overlay後標注[i-N..i])，N = config `pipeline.rolling_context_segments`，
    **不新增 retranslate_context_sentences**，主上裁示 2026-08-13）。
  - **skip 判定擴展（orchestrator:1452）**：`target 非空 AND digest==重算` →
    保留；不符 → **重譯窗口 k..k+N**（自己 + 後 N 句）。避免全書重翻。
  - **機制本體（計算/skip 判定/meta 寫入/測試）= T04 owns**（T04 implement.md
    Step 2/3/4/5）；本任務只做「orchestrator 翻譯流程對接 T04 交付的機制」+
    驗證（不重複實作計算/寫入）。
  - **T04 機制已落地（2026-08-13 實作完成，對接點確定）**：`nlp_digest_for`
    純函數已實作（`trans_novel/nlp/digest.py`）；skip 判定 + meta 寫入已在
    `orchestrator.py`（`_resume_batches` retainable 參數 / `_nlp_digest_map` /
    `_translate_chapter`）落地；19 tests 全綠。**本任務對接時直接呼叫 T04
    交付的機制，勿再自建 `_compute_nlp_digest`**（P1 所有權矛盾已統一，見
    T04 prd「REDESIGN 影響面」+「實作完成 + Oracle 審查裁定」段）。
  - **舊 chapters 無 digest → 失效重譯一次遷移（2026-08-13 審查補注）**：
    本機制首次落地後，**既有已譯 chapter 的 `segments[].meta.nlp_digest` 為缺省**
    （REDESIGN 前無此欄位）。skip 判定 = `target 非空 AND nlp_digest == 重算值`
    ——缺 digest 者 `nlp_digest == 重算值` **不成立** → 依判定**重譯**。這是一次
    性遷移成本：所有舊譯文會「被當失效」重譯一次。**這不是缺陷，是機制該有的
    行為**——因為舊譯文翻譯時根本沒有「翻譯輸入戳記」可對齊，無法證明其輸入
    未變。**是否要全量觸發、或提供 `--force` 抑制，屬 implement 決策**（見
    implement.md 遷移注記）；但語意上「舊檔無 digest → 失效」必須明載，避免
    未來 AI 誤把「全量重譯一次」當 bug。

### 衝突舊語標記（v12 → REDESIGN）

- **[DEPRECATED by REDESIGN（2026-08-13）]** 「`apply_pos_ner_overlay` 同時
  overlay 套 POS+NER」→ overlay **只套 POS**；NER 已 dict 修正落 sidecar，
  不需 overlay。`render_source_annotations` 消費 overlay 後標注 = sidecar（NER
  修正後）+ POS overlay。
- **[DEPRECATED by REDESIGN（2026-08-13）]** 「overlay 後標注即修正後標注」
  → REDESIGN 需再經 **nlp_digest** 判斷是否重譯：digest 變 → 該句 + 後 N 句
  重譯（契約 6），非全部重翻。
- **[DEPRECATED by REDESIGN（2026-08-13）]** 「orchestrator:1452 現行 skip 判定
  （target 非空）」→ 擴展為 `target 非空 AND nlp_digest==重算值` 才保留。

---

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
  （**五態**：`"<mtl>"` / +`eos:<eos_model>` / +`dict:<identity>` / 並存 /
  **`phase:<tok>|<pos>|<ner>`（架構 C per-phase 模型，2026-08-15）**——缺省
  phase 以 `-` 表示，全 null per-phase dict 維持 MTL 格式；格式 SSOT =
  `.trellis/spec/backend/flow-diagrams.md`「架構 C 模型層」段）——EOS 開關 /
  換模型 / per-phase 模型 / NER dict 任一變 → 舊 sidecar 判無效重跑；
- `"".join(sentences) == source` 逐字元契約（含 `\u3000`/`…` 排版線索）是
  translator 讀取投影的合法性前提。

契約 SSOT：`.trellis/spec/backend/layout-clues-reflow.md` §3-§4。

## 主上原話（v12 決策依據，勿再犯）

> **定案 B（translator 直接吃 nlp）**：「Yes, I want translator to reference
> or 直接吃 nlp」——不走 glossary 間接通道，overlay 後標注進 translator prompt。

> **定案 A（側車/載體）**：「Why must splited to so many json? Keep source,
> final update state in one json?」——修正載體合一為 **corrections.json**
> （POS+NER 靠 `kind` 區分），非 pos.json/ner.json 雙檔。
> `[DEPRECATED by REDESIGN（2026-08-13）]`：單檔合一精神**保持**，但
> corrections 結構改 B——頂層 `pos` + `ner_dict_tags` 取代 `kind`（NER 移出
> overlay，改走 HanLP `dict_tags`）；「POS+NER 靠 kind 區分」語已過時。

> **價值排序（主上原話，master-quotes §1 逐字全文）**：
> 「HanLP 跑一次很貴（模型推斷）=> no true。LLM 跑才貴。為什麼我要引入
> nlp，就是他很快，還比較好。fuck you」
> 「nlp，就是很快，還比較好，但又沒有那麼好 60 分而已。重新設計一次。
> 以 nlp 為主，LLM auto fix 為輔。NLP 初稿一點都不重要。LLM REVIEW 修過才
> 80 分，我還能續修才重要，才 100 分。」
> 「我高估了機器的品質」
> ——raw 非資產，貴的是 LLM（cloud）；設計核心 = 讓主上續修順暢。overlay 是
> 消費端即時純函數（**不落盤、不寫 sidecar**；sidecar = 只讀 raw baseline，
> HanLP runner 唯一寫入者）。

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
  `[DEPRECATED by REDESIGN（2026-08-13）]`：結構改 B——頂層 `pos` 陣列 +
  `ner_dict_tags` 取代 `kind`（不含 `schema_version`）；NER 移出 overlay、改走
  HanLP `dict_tags`（無 kind/from，BMESO N-gram，on-disk list-of-objects 載體，
  load 轉 tuple dict 供 T06 注入）；POS 仍保留 from/occurrences/scope/confidence。
- **translator 呼叫點**：orchestrator.py:2945 `_process_batch` → :2963
  `translate_batch`（batch = `_pack_contiguous` :2929 連續塊）。
- **對齊保證**：等長數組 + 逐段兜底（translator.py:61-64,107-123），不得破壞。
- **測試模式**：translator 測試 mock `_ask_json`（既有）；extractor 標注測試
  既有（test_extractor）。

## Requirements

> ⚠️ **歷史語（v12 時期）**：本 Requirements 段原文以 `apply_pos_ner_overlay`
> 套 POS+NER 描述標注來源。**現行**：NER 修正走 HanLP dict_tags 通道（T06
> 注入 → sidecar 落修正後標注），**無 NER overlay**；overlay 僅 POS
> （refine.py:493）。本段不得作現行實作依據——現行以「REDESIGN 影響」段為準。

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
