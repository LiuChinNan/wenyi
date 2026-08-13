# PRD — 用 HanLP 句/段分割替代字數分段

> 父任務：`08-11-prepare-nlp-loop`（meta）。
>
> **版本狀態（2026-08-13）：REDESIGN 定稿 CURRENT**。本任務經主上多輪 redesign
> 裁示（2026-08-13）收斂為「**per-stance 標注進 translator + nlp_digest 失效重譯
> 機制**」，取代 v1「EOS 句界投影」定位。v1 全文保留（DEPRECATED 標記，決策軌跡
> 不刪）；**現行契約以本檔「REDESIGN 定稿」段為準**。

## REDESIGN 定稿（2026-08-13 主上多輪裁示收斂，現行契約）

> **本段是 T04 現行契約 SSOT（HIGH-ENTROPY，禁止精減）**。2026-08-13 主上多輪
> redesign 裁示收斂，本任務從「EOS 句界投影」轉型為「**per-stance 標注進 translator
> + nlp_digest 失效重譯機制**」。下方 v1（Goal/Requirements/Background/AC）語意被
> 本段取代；**任何未來 AI session 讀本檔，以本段為準**，v1 段僅是決策軌跡。

**引爆點（主上原話，一字不改——本輪 redesign 的起因）**：

> 「等等，我不懂 ja，所以我只能看譯出來的 zh_TW 對照上下文，猜測是不是譯錯了。
> 所以回來修正 ner，來重跑整個 PIPELINE。當然要重譯。改了斷句，不重譯，如何
> apply new NER & new zh_TW OUTPUT?」
> 「當然，要避免全書重翻，但是要確保修正 ner 後有改斷句的 chapter 要重譯吧」

**per-sentence 標注需求（主上重申，一字不改）**：

> 「我再重申一次，TOK / POS / NER 的 per santance output 要跟 source santance
> 一起餵給 LLM translator，以增進翻譯正確率」

**領悟（state 實錘）**：**現有 segment 已是 stance 級翻譯單位**（ch10 實測 218 段、
source 中位 31 字元、max 97 = 日文輕小說句長）——「每句翻」= 現有翻譯機制，**不需
重構 Document**。缺的是：① per-stance 標注進 translator（T09）；② 標注變更的
失效重譯機制（nlp_digest）。

### 契約 1：翻譯單位 = 現有 chapter segments（= stance）
- 不動 Document、不動 segmenter、不動 translator 對齊（等長數組）。

### 契約 2：per-stance 標注（T09 落地點）
- sidecar `segments[].{tok,pos,ner}`（runner 已產）= per-stance 標注。
- T09：overlay 後標注 render 進 translator prompt（`$nlp_annotations`）。

### 契約 3：NER 修正通道 = HanLP dict_tags（全走）
- **手動白名單 + corrections 自動生成**，合流注入 MTL pipe 的 ner task
  （`pipe.tasks["ner/..."].dict_tags = {...}`；本地 source 實錘：
  `multi_task_learning.py:111` tasks dict、`tag_ner.py:110` dict_tags）。
- key = N-gram tuple（**2 prefix + target** 或 **target + 2 suffix**，主上定案）；
  value = 與 key 等長 BMESO tuple（官方 ner_stl.ipynb 實錘：
  `{('名字', '叫', '金华'): ('O', 'O', 'S-PERSON')}`）。
- **無 kind、無 from**（dict_tags 純覆寫，longest-prefix-matching，tagger.py:185-191）。
- 注入時機 = **prepare-nlp 重跑時**（sidecar 落 dict 修正後標注；寫入者仍僅 HanLP runner，
  sidecar 契約不破）。
- NER 修正不需 overlay（dict_tags 已落 sidecar）。

### 契約 4：POS 修正通道 = corrections（保持 v12）
- LLM 自動 → overlay 消費端即時純函數（refine.py:493）。
- POS **保留 from**（from-match 防錯位，Oracle #3——LLM 全書自動修正需現標注 == from
  才套用，防同詞異義誤改）。

### 契約 5：corrections 結構（主上裁示 B）——頂層 key 取代 kind
```json
{"revision": 7, "refined": {"3": {"revision": 7, "updated_at": "..."}},
 "pos": [{"target": "ペニス", "to": "NR", "from": "NN",
          "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
          "scope": "global", "confidence": 0.97, "comment": "專名（器官）"}],
 "ner_dict_tags": [{"tokens": ["前詞1","前詞2","秀一くん"], "tags": ["O","O","S-PERSON"]}]}
```
- **載體（on-disk JSON）**：`ner_dict_tags` 用 list-of-objects（`[{tokens, tags}]`），
  load 時轉 `dict[tuple[str,...], tuple[str,...]]` 供 HanLP 注入（T06 職責）。API 層
  tuple dict 表示（HanLP `dict_tags`）見契約 3——`{('前詞1','前詞2','秀一くん'):
  ('O','O','S-PERSON')}`；兩者互為表示，勿混淆。
- `pos` = POS 修正條目（overlay 消費）；`ner_dict_tags` = LLM 自動生成的 NER dict_tags
  （prepare-nlp 注入）；手動白名單另存（同 dict_tags 形狀）。
- **kind 欄位移除**（頂層 key 當 hint）。

### 契約 6：失效機制 = nlp_digest per stance（只 +N）
- `nlp_digest[i] = sha256(analyzer_id + overlay後標注[i-N..i])`，
  N = config `nlp.retranslate_context_sentences`（預設 2）。
- 改 NER dict → prepare-nlp 重跑 → sidecar NER 變 → digest 變；
  改 POS corrections → overlay 變 → digest 變 → **失效範圍 = k..k+N**
  （自己 + 後 N 句；rolling context 語意：前文含改句的新譯文，前面譯句不受影響）。
- skip 判定：`target 非空 AND nlp_digest == 重算值` → 保留；不符 → 重譯窗口
  （orchestrator:1452 現行判定擴展）。
- **避免全書重翻**（主上核心約束）：只重譯失效窗口，其餘原樣。

### 契約 7：EOS（本任務原名）降級 + 語義擴散不可得
- 段已≈句 → EOS 降為「長段細分」可選優化（非核心，不綁首版）。
- 語義擴散工具：HanLP 2.1.3 **無 ja 語義模型**（實測 introspect：SDP zh/en only、
  coref 模組不存在、SRL zh only、AMR en/zho、STS zh only）→ 自動擴散不可行，
  **±N config 取代**（主上接受）。

### REDESIGN 影響面（跨任務）
- T03/T05：corrections 結構 `kind` → `pos`/`ner_dict_tags` 頂層 key；NER 移出 overlay。
- T06：NER dict_tags 注入端實作（手動白名單 + corrections ner_dict_tags → MTL ner task）。
- T08：review-nlp 修 NER → 產 `ner_dict_tags`（dict_tags 形式）。
- T09：translator 吃 sidecar（NER 已 dict 修正）+ POS overlay → nlp_digest 接線 + skip 判定。

> **v1（下方）DEPRECATED**：EOS 句界投影定位、analyzer_id 複合失效、u3000 佔位保護
> （C'）仍有效技術資產；但「句子=sidecar 投影、消費端選用」語意被 REDESIGN 取代——
> 翻譯單位已是 stance，句子細分僅為可選優化。
>
> **版本狀態（2026-08-12）：v12 CURRENT**。本任務是 **EOS 句界能力**任務，**與
> v12 三硬改正交**——v12 只改 corrections 載體（pos.json/ner.json → corrections
> .json 單檔）、sidecar 寫入者（只讀 raw，僅 HanLP runner）、overlay 形式（消費
> 端即時純函數不落盤），**不影響「句界切分」能力本體**。但本任務引用 sidecar /
> T03 契約時**需對齊 v12**（sidecar 只讀 raw、寫入者僅 HanLP runner、overlay
> 消費端即時純函數不落盤、corrections.json 單檔合一；見 Background 因果段）。
> EOS 句界能力**不綁首版**：`--sentence` 定位用現有 segment_ref，無需 EOS
> （見下方主上原話 + 決策軌跡）。

## 主上原話（--sentence 定位需求 + EOS 延後依據，勿轉述）[DEPRECATED by REDESIGN（2026-08-13）]

> **[v1 語，僅決策軌跡]**。REDESIGN 後本任務核心 = nlp_digest 失效機制（見上方
> REDESIGN 定稿段）；「--sentence 用 segment_ref」屬 T08 review-nlp 定位契約
> （不變），「EOS 句界」降為長段細分可選優化（契約 7）。本段保留原 v1 決策軌跡。

> **主上 6 步規格第 5 步**（意圖原典 §0.3，一字不改）：「Use `review-nlp`
> command to review/refine POS /NER by chapter or by stance with arg to
> override confidence level upper.」——主上規格只要求 **by chapter or by
> stance** 定位，**未要求語言學句界（EOS）**。這是本任務「`--sentence` 用
> 現有 segment_ref 即可定位」的上游需求。

> **主上定案 1A+1B**（意圖原典 §0.4，meta prd 定案）：「by stance = by
> sentence + by paragraph 都要」：`--sentence S` 用**現有 segment_ref**
> `ch{N}:text{M}:seg{K}`（現有標注即有，沿 review_evidence.py:40-57
> SegmentRef.ref）；`--paragraph P` 用章內 text_segments 連續塊。

> **EOS 延後定案（主上定案，meta prd/design 2026-08-12）**：EOS 句界**不綁
> 首版**。現行句子切分是 regex（`ingest/segmenter.py:25`）+ 字數上限
> `max_chars_per_segment`（1200），`--sentence` 用 SegmentRef 即可定位，無需
> 語言學句界。本任務（EOS 句界能力）**可延後**，不阻塞 meta 命令層交付。

## 決策軌跡（EOS 句界為何可延後）

- **選了什麼**：`--sentence` 定位用**現有 segment_ref**（`ch{N}:text{M}:seg{K}`，
  現有標注即有，不綁 EOS）；EOS 句界能力（本任務）**降為可延後的進階優化**，
  非 review-nlp 定位的前置依賴。
- **否決了什麼**：否決「`--sentence` 需先有語言學句界才能用」的假設——主上
  6 步規格第 5 步（by stance）本就可用既有 segment 定位，不必等 EOS。
- **為什麼**（主上定案）：現行句子切分（regex + 字數上限）已足以支撐
  `--sentence` 定位；EOS 是「翻譯網格下探到語言學句子」的進階目標，不綁首版
  即不阻塞 meta 命令層交付。
- **代價**：翻譯網格暫時維持「字數段」粒度，batch 對齊 / glossary 抽取享受
  不到語言學句邊界；本任務完成後 `--sentence` 可選用 EOS 細分，但非首版必要。
- **版本演進**：v9 `--sentence ch{N}-text{M}`（review_loop.py:751）→ **v12
  `ch{N}:text{M}:seg{K}`**（SegmentRef 同構；v9 格式為 Oracle 對抗性修正，
  見 T08 prd Background 定案 1A+1B）。

## Goal [DEPRECATED by REDESIGN（2026-08-13）]

> **[v1 Goal，僅決策軌跡]**。REDESIGN 後本任務核心交付 = **nlp_digest per-stance
> 失效重譯機制**（見上方 REDESIGN 定稿段契約 6）；「翻譯粒度下探到句子」的 v1 目標
> 由契約 1 取代——翻譯單位已是現有 segment（= stance，實錘段≈句），不需句子層。
> EOS 句界僅為契約 7「長段細分」可選優化。

將翻譯粒度（翻譯網格）下探到「句子（stance）」層級，以 HanLP 句子分割（EOS 模型）做源文切分，取代/補強現有的「字數閾值 + 標點 regex」分段。目的：翻譯/對齊的原子單位從「字數塊」變為「語言學句子」——batch 對齊、review 對齊、glossary 抽取都因更精準的邊界而受益。

## Background（證據）

- 現有切分三層（explorer 報告）：
  1. reader 按標題/空行分章分段（`text_reader.py:40-84`）
  2. 超長段按句末標點 regex `_SENT_SPLIT = re.compile(r"(?<=[。．.!！？?…\n])")` 拆（`segmenter.py:25,47-66`）
  3. 批內按 `max_chars_per_batch` 字數貪心打包（`segmenter.py:147-166`）
- 切分依據是**字數 + 標點啟發式**，非語言學句邊界。
- HanLP runner（`runner.py:19-22`）只載 MTL 模型、只出 tok/pos/ner，**無 SENT/EOS 組件**，故目前無法直接拿句界切分。
- HanLP EOS 模型（`eos.html`）：zh 有 `UD_CTB_EOS_MUL`（UD2.3+CTB9）；ja EOS 模型待確認（eos 頁截斷未見，設計階段需補抓）。
- **T01 落地後的契約關係（2026-08-11，Oracle review 釐清因果）** **[DONE — T05 前狀態，歷史決策軌跡，非現行契約]**：sidecar 曾定型 `[定]`（schema_version/source_digest/analyzer_id + segments + lexical_evidence）。**T05（2026-08-13）已移除 schema_version 欄位**——現行契約 = `source_digest` + `analyzer_id` 兩項（見 flow-diagrams.md T05 段、glossary-guidelines.md §Common Mistakes，勿把 schema_version 寫成現行 sidecar 欄位）。**`source_digest` 只 hash 章節 index/segment source（runstore.py:37-52），不涵蓋 EOS 模型、EOS 開關或句界演算法**——所以：
  - **源文變動** → `source_digest` 變 → 觸發 analysis 重建（既有機制）。
  - **EOS 設定/模型變動** → `source_digest` **不變** → 需由 **composite `analyzer_id`**（模型身分含 EOS 組件）或本 task 的 **analysis/rebuild fingerprint** 失效舊句界。
  - ~~**sentence-boundary 欄位首次加入 sidecar 時 → 遞增 `NLP_SCHEMA_VERSION`（runstore.py:34），舊檔視為過期重跑**~~ **[DEPRECATED，被 T05（2026-08-13）取代]**：T05 移除 schema_version 欄位本身（主上裁示「不要 json schema version」）；v1 改以 `sentences` **可選欄位** + analyzer_id 複合身分承擔失效語意（見下 v1 設計修正）——「可選欄位零破壞」精神不變。
  - 此因果必須寫死在設計中，避免「換 EOS 模型後舊句界被當有效」的靜默誤用（與 T01 契約同源的精神：校驗不符即重跑）。
  - **v1 設計修正（2026-08-13，design.md §3.1 契約決策取代本段舊提議）**：`sentences` 採**可選欄位**——可選欄位對舊檔零破壞（缺欄位 ≠ 無效），失效語意完全由 **analyzer_id 複合身分**（`"<mtl>|eos:<eos_model>"`）承擔，**不靠版本遞增**。**現行契約語**：T05（2026-08-13）已移除 schema_version 欄位（主上裁示「不要 json schema version」），sidecar 現行欄位 = `source_digest` + `analyzer_id`（+ segments/lexical_evidence），**無 schema_version**；「零破壞」精神由可選欄位延續。見 design.md §2.3/§3.1。
   - **v12 注意（2026-08-12，主上定案 A 後）** **[DONE — T05 前版本語，現行以下段為準]**：v12 曾言「`NLP_SCHEMA_VERSION` 維持 V1 **不遷移**」（confidence/provenance 留 **corrections.json**，sidecar = **只讀 raw baseline**，寫入者**僅 HanLP runner**；overlay = 消費端即時純函數**不落盤**——見 flow-diagrams.md v12、glossary-guidelines.md §6、meta design）。**現行契約語**：本任務新增 sentence-boundary 欄位採 **`sentences` 可選欄位**（§3.1），**不涉及版本遞增**——T05（2026-08-13）已移除 schema_version 欄位，無版本可 bump；失效語意由 **analyzer_id 複合身分**承擔，overlay 維持消費端即時純函數**不落盤**，避免與 v12「sidecar 只讀 raw，寫入者僅 HanLP runner，overlay 消費端純函數不落盤」契約衝突。

## Requirements [DEPRECATED by REDESIGN（2026-08-13）——v1 EOS 投影語，僅決策軌跡]

> **[v1 Requirements，僅決策軌跡]**。REDESIGN 後現行需求 = 上方 REDESIGN 定稿段
> 契約 1-7（核心 = nlp_digest 失效機制 + corrections 結構 B + NER dict_tags 通道）。
> 下方 v1 條目（EOS 模型載入、sentences 投影、消費端選用）僅剩「長段細分可選優化」
> （契約 7）價值，非首版核心。

（[DONE — 設計已閉合（design v1），語意以 design.md 為準]）

1. 提供 config 開關啟用 HanLP 句子分割（見 `nlp-config-params` 任務的 `token_eos`）。**[已落地 T02，2026-08-12]**
2. 加載 EOS 模型（**zh/ja 共用 `UD_CTB_EOS_MUL` 多語模型**，Gate 1 閉合，design §2.1），從 HanLP 輸出取得句子邊界。**[DONE]**
3. ~~源文切分優先使用語言學句界；模型不可用/失敗時 fallback 到現有 regex。~~ **[DEPRECATED by design v1 §2.2]**：實際語意 = **EOS 是 sidecar 投影，不是重切 Document segments**——句界寫入 `segments[].sentences` 可選欄位；EOS 不可用/失敗 → 不寫欄位、消費端走原路（fallback 由「欄位缺省」語意承擔）。重切會引爆全書重譯 + corrections 失效（design §2.2 因果，警示 §10）。
4. ~~翻譯網格以句子為最小單位（「stance」），而非字數塊。~~ **[DEPRECATED by design v1 §6.2]**：降級為「**提供句子級細分能力（句界投影），消費端選用**」——translator batch packing（`_pack_contiguous`）不改，句子級翻譯網格列後續。

## Open Questions（[全部 DONE — design v1 §2/§3 閉合，2026-08-13]）

- ~~ja 用哪個 EOS 模型？~~ **[閉合：design §2.1 Gate 1]** — ja 與 zh 共用 `UD_CTB_EOS_MUL` 多語模型（本地 `hanlp/pretrained/eos.py:6` 唯一 EOS 常量 + librarian 外部查證 UD 2.3 涵蓋日文；V2 spike 實測 ja 標點（。！？）全在 eos_chars，missing NONE）
- ~~句分割與現有 `max_chars_per_segment` 如何共存？~~ **[閉合：design §2.2 Gate 2]** — EOS 是投影不是重切；Document segments 維持 regex + 字數貪心完全不動，EOS 只在 sidecar 投影層記錄句子細分
- ~~是否影響 glossary 抽取 / review 對齊（句級 vs 段級）？~~ **[閉合：design §3.2]** — segments 結構不變 → occurrences 四元定位不變 → corrections 零影響；EOS 變更 → analyzer_id 變 → sidecar 重標註，refined 綁 source_digest（不變）→ refine 記錄仍匹配（正確語意）

## Acceptance Criteria [DEPRECATED by REDESIGN（2026-08-13）——v1 EOS 投影語，僅決策軌跡]

> **[v1 AC，僅決策軌跡]**。REDESIGN 後現行驗收 = implement.md「執行 Checklist
> （REDESIGN）」Step 1-7（config N → digest 計算 → skip 判定 → 寫入 → 測試 →
> 驗證 → spec）+ 上方契約 1-7。下方 v1 AC（sentences 投影、EOS fallback）僅
> 契約 7 可選優化殘餘。

（草案；#1/#3 語意已由 design v1 §2.2/§6.2 修正為投影語意——勿按字面重切 segments）

- [ ] config 啟用後，EOS 產生句子邊界投影寫入 sidecar `segments[].sentences`（**可選欄位**）。~~源文按 HanLP 句子邊界切分（非字數）~~ **[DEPRECATED by design v1 §2.2：投影不重切，Document segments 結構/字數切分不變]**
- [ ] 模型不可用/失敗時**不寫 `sentences` 欄位**、消費端走原路，行為不退化（等價「fallback 現有 regex」，由欄位缺省語意承擔）。
- [ ] ~~翻譯輸出網格粒度為句子級~~ **[DEPRECATED by design v1 §6.2：降級為「提供句子級細分能力，消費端選用」]**；對齊保證（等長/批內）不破壞。
- [ ] 新增離線/單元測試覆蓋句分割路徑 + fallback（mock 不跑真模型）。
- [ ] **v12/T05 相容**：`sentences` 可選欄位加入不破壞 sidecar 契約（只讀 raw、
      寫入者僅 HanLP runner）與 overlay 即時套用（消費端純函數不落盤）；**無版本
      遞增**——T05 已移除 schema_version 欄位，缺 sentences ≠ 無效，失效語意由
      analyzer_id 複合身分承擔（EOS 變更 → analyzer_id 變 → 重標註）

## 依賴

- 父任務：`08-11-prepare-nlp-loop`（meta；可延後，不阻塞命令層首版）。
- **必等**：`nlp-config-params`（T02）先提供 `token_eos` 開關 + EOS 模型名選擇與白名單校驗
  （**已落地 2026-08-12**；T02 只做選擇/校驗，**EOS 模型載入、句界切分、fallback 屬本 task**——
  所有權邊界見 T02 prd.md 高熵上下文 §EOS 所有權重疊裁決）。
- 契約上游：`r18-resume-nlp`（T01）sidecar 契約 [定]——句界作為第二投影寫入/擴展 sidecar，digest 驅動重建。

## Deferred from r18-register-keep oracle review（2026-08-10, session `ora-1`）

- **D6 — sentence boundary 作為 source analysis 的第二投影**：句界是同一源文分析的第二個投影，不是新狀態。本 task 擴展 sidecar record 的 sentence-boundary capability（~~加入時遞增 `NLP_SCHEMA_VERSION`~~ **[DONE — 被 v1 設計/T05 取代]**，現行採 `sentences` **可選欄位**、無版本遞增、schema_version 已移除）；消費與失效遵循 T01 digest 契約（源文變 → digest 變 → 重建；EOS 設定變 → `analyzer_id`/fingerprint 失效）；保持 `Document→Chapter→Segment` 對齊。
- 依賴：`r18-resume-nlp`（sidecar 契約 owner）先定型 record + digest——**已落地 [定]（2026-08-11）**，本 task 在契約之上擴展 sentence boundary 欄位（~~契約版本遞增 `NLP_SCHEMA_VERSION`，runstore.py:34~~ **[DEPRECATED，被 T05（2026-08-13）取代]**：schema_version 已移除，現行以 `sentences` **可選欄位**擴展，無版本遞增）。
- 來源：`ora-1 / ses_0141ffbceffea8NLYkaHmZNSDI`。

---

## Appendix A — DEPRECATED v9 對照（2026-08-12，meta 方向糾正 + v12 對齊後）

> Deprecated by v12（2026-08-12，主上定案 A 後）。保留決策軌跡，不刪。

- **v9 `--sentence` 格式**：`ch{N}-text{M}`（review_loop.py:751）。**v12 修正為
  `ch{N}:text{M}:seg{K}`**（SegmentRef.ref 同構，review_evidence.py:40-57；
  v9 格式為 Oracle 對抗性修正，見 T08 prd Background 定案 1A+1B）。本任務若
  EOS 完成後讓 `--sentence` 可選用語言學句界細分，仍沿用 SegmentRef 定位格式。
- **v9 「overlay 重建 sidecar」語意**：本任務早期版本曾以「overlay 重建」描述
  消費端套用。**v12 改為「overlay 消費端即時純函數不落盤」**——sidecar 只讀
  raw，寫入者僅 HanLP runner；不得把 overlay 誤讀為落盤重建 sidecar
  （違者 = v9 復辟，見 T03 research 意圖原典 §8 警示）。
- **v9 「V1 相容」AC 措辭**：早期 AC 寫「v9 相容」。v12 對齊後改為「v12 相容」
  （見 Acceptance Criteria），指 sidecar V1 契約不遷移 + overlay 即時套用語意，
  非 v9 載體。
