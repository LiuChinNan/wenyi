# prepare-nlp 命令家族與資料清洗循環（meta task PRD）

> Meta task: `08-11-prepare-nlp-loop`。本檔是需求與決策的 SSOT（why + 定案軌跡）。
>
> **版本狀態（2026-08-12）：v9 CURRENT / v3 DEPRECATED**。
> 主上第三次方向糾正後，本任務家族的核心方向從 v3「人工 review → set → freeze →
> HanLP dict 注入重標註」改為 **v9「LLM 自動修正 POS/NER 標注寫入 correction ledger
> → translator 直接吃標注 → 主上看 ZH 譯文 → review-nlp 針對性 refine → 重譯」**。
> 完整方向糾正軌跡、主上原話與決策過程見
> `08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`（**high-entropy 意圖原典，
> 最優先閱讀**）；v3 舊方向全文保留於本檔 **Appendix A（DEPRECATED）**，不刪決策軌跡。
>
> 命令架構與資料契約細節見 `design.md`；執行分解見 `implement.md`；
> 流程圖與狀態機見 `.trellis/spec/backend/flow-diagrams.md`。
> 子任務：9 個（T01-T09，含 T07 DEPRECATED），見 §子任務分解（v9 映射）。

## Goal（v9，2026-08-12 定稿）

為無 NLP 背景的主上建立「**源文 NLP 標注修正閉環**」：`prepare-nlp`（HanLP 標注 +
LLM 全書自動修正 POS 寫入 correction ledger）→ `translate`（translator 直接吃
overlay 後標注）→ 主上讀 ZH 譯文發現錯 → `review-nlp`（by chapter/sentence/paragraph
範圍 refine POS/NER、可覆蓋 confidence 門檻）→ `translate` 重譯 → 收斂。

**Why（第一性）**：源文 POS/NER 標注錯（HanLP 對 R-18 語料不可信）→ 譯文錯。
主上不懂 JA、只看最終 ZH 譯文（C3）→ 唯一人工回饋通道是譯文。因此需要一條
「**譯文錯誤 → 源文標注修正 → 重譯**」的回饋迴路。**目標不是更好的模型，而是
把「人工審譯文發現的錯誤」轉成「源文標注的確定性修正」**，全自動套用
（C5：fixer 全自動），低 confidence 留 ledger 供主上檢視（C6：COMMENT 機制）。

**主上親寫 6 步規格（一字不改，v8/v9 骨架）**：

> 「對不起，這不我要的。我要的是這個:
> 1. `prepare-nlp` command
> 2. Use HanLP to token / POS / NER.
> 3. use LLM to 修正/回寫 POS 標注（POS.json 可能是 nlp JSON 的側車檔，或
>    HanLP 的 POS 詞典）by all book。with default confidence level upper
>    (should be in config.yaml)
> 4. following `translate` command. and I review final ZH translation and
>    I found error:
> 5. Use `review-nlp` command to review/refine POS /NER by chapter or by
>    stance with arg to override confidence level upper.
> 6. Use `translate` command to translate again」

## 核心模型（v9，Oracle 審查定案）

**單一 SSOT：correction ledger**（`state/<book>/nlp/pos.json` + `ner.json`）。
nlp sidecar（`nlp/ch{N}.nlp.json`，**V1 schema 不遷移**）是**衍生投影（只讀）**，
由 ledger 確定性 overlay 重建。三份可寫真相（sidecar / POS.json / NER.json）的
問題在 Oracle 審查被否決（見 §Oracle 審查），**正確目標 = per-book correction
ledger 驅動衍生 sidecar**（Oracle geju 判斷）。

```
 ① prepare-nlp <input> [--confidence X]
      HanLP tok/pos/ner → sidecar（V1，不變）
      LLM 全書自動修正 POS（filter kind=pos）→ correction ledger pos.json
      （conf ≥ 門檻自動寫；低 conf 留 ledger 帶 key 不套用）
      overlay 重建 sidecar（從 ledger 確定性重建，消 LLM 重跑隨機）
 ② translate <input> → orchestrator 讀 overlay 後標注 → translator 直接吃
 ③ 主上讀 ZH 譯文，發現錯（源文 POS/NER 標注錯 → 譯錯）
 ④ review-nlp <input> [--chapter N] [--sentence S] [--paragraph P]
      [--confidence X] [--show-low]
      範圍內 LLM review/refine POS+NER，X 覆蓋 config 門檻
 ⑤ translate <input> 重譯 → 主上再看
 ⑥ 收斂：譯文對 / 無新修正
```

**三個定案（2026-08-12，主上明確回答）**：

1. **by stance = by sentence + by paragraph 都要**（1A + 1B）：`--sentence S`
   （segment 級，`ch{N}-text{M}`）+ `--paragraph P`（章內 text_segments 連續塊）
   都要，可與 `--chapter` 組合。
2. **translator 直接吃 nlp 標注**（選項 B）：勘察發現「translator 不吃 nlp」
   後，主上回：「Yes, I want translator to reference or 直接吃 nlp」——不走
   glossary 間接通道，overlay 後標注進 translator prompt。
3. **low-confidence 出口**：主上原提「maybe confidence is nlp/ch*.json's key.
   with `review-nlp --show-low`」——Oracle 審查後修正為 confidence 帶 key 留
   **correction ledger**（sidecar 維持 V1 schema 不遷移），`--show-low` 掃
   ledger。**精神不變：低 confidence 可查、可轉人工**。

## Oracle 審查（2026-08-12，判 v8 NO-GO → v9 修正）

> Oracle 用第一性原則 + 對抗性審查 + geju/goudi。**方向不推翻**（主上規格不動），
> 六項落地契約問題 v9 逐項修正。完整表見 T03 research 意圖原典 §2。摘要：

| # | Oracle 缺陷 | v9 修正 |
|---|---|---|
| 1 | confidence 寫 sidecar 需 V2 schema/遷移 | confidence 不進 sidecar；留 correction ledger（帶 provenance）；sidecar V1 不遷移 |
| 2 | metadata word→{pos,...} 不能直接作 HanLP dict_tags | ledger = 唯一 SSOT；sidecar 是投影；T06 從 ledger 生成 dict_tags 投影 |
| 3 | 按 target 全書覆寫 → 同詞異義/未切詞必誤覆寫 | fix 必帶 occurrence（chapter/segment/token + from-match 驗證）；僅 scope=global 升全域條目 |
| 4 | prepare 僅修 POS（prd）design 卻修 NER → 不一致 | prepare-nlp 只 filter kind=pos；review-nlp 修 pos+ner |
| 5 | sidecar、POS/NER.json 都可寫，優先序未定；LLM 重跑隨機 | ledger revision + 翻譯前確定性 overlay 重建 |
| 6 | implement 全 mock；--paragraph 編號/映射未定 | 補真 HanLP + 真 provider smoke；--paragraph = 章內 text_segments 連續塊 |

Oracle goudi：「最小步 = 真實單章、固定 sidecar、單一 span POS 修正 → overlay →
捕獲 prompt → live smoke；無法穩定定位 span 或重跑結果漂移即停。」

## 底層約束（C1-C6，主上反覆強調，不可違背）

| # | 約束 | 原文/來源 | 設計含義 |
|---|---|---|---|
| C1 | 不信任本地 LLM | 「不信任本地 LLM」 | 必須用 cloud LLM（config tier）|
| C2 | 不信任 HanLP 的 POS/NER 標注 | 「不信任 HanLP」 | HanLP 標注只是「初始值」，必須被 LLM 覆核 |
| C3 | 主上不懂 JA，只能看最終 ZH 譯文 | 「不懂 JA，只能看最終 ZH 譯文」 | 主上的審核介面 = ZH 譯文；唯一人工回饋通道 |
| C4 | 不要 LLM 審 ZH 譯文 | 「你錯了。不需要 LLM agent 去審 ZH 譯文。我會自己看 ZH 譯文來判斷 POS / NER 標注對不對。」 | LLM 只修源文標注（POS/NER），不審譯文 |
| C5 | fixer 全自動 | 「任何 fixer 都是自動的」 | 修正動作不逐步問主上 |
| C6 | 半自動 = 自動修正留 comment + confidence，低 confidence 透過 COMMENT 機制轉主上 review | 「repo 已有 review/qa pipeline。人家會留下 comment, confidence level. level 不高的會透過特定的 COMMENT 讓我 review」 | 沿 repo 既有 review/qa 模式（glossary conflicts → resolve）|

## Background（已確認事實，file:line 證據）

### 現況：命令面
- CLI 為 Typer（`trans_novel/cli.py:98`）：translate / prepare / review / polish / qa / status / report / assemble / glossary(list|conflicts|resolve|refine)
- 唯一 NLP 入口：`prepare --nlp`（cli.py:565-569）；**translate 目前不觸發 nlp**（v9 要改）
- `prepare-nlp` / `review-nlp` 命令不存在（grep 零命中，2026-08-11 規劃期；現由本 meta 子任務分解實作）

### 現況：NLP 管線
- HanLP 2.1.x + torch（zh/ja 各一 MTL 模型，`nlp/runner.py:19-22`）；lazy load + 進程內單例 `_PIPE_CACHE`（runner.py:35,66-79）；模型授權 CC BY-NC-SA 4.0（僅研究用途，runner.py:6-7）
- 呼叫鏈：`prepare --nlp` → `_run_nlp_annotate`（orchestrator.py:608-641；續跑分支 :540-546；PDF 續跑 `_resume_nlp_annotate` :643-661）→ `HanLPRunner.run_document`（runner.py:141-178）→ `parse_segment`（tok/pos/ner）→ `aggregate_chapter`（名詞/NER 聚合 top 50）
- 產物：`state/<book>/nlp/ch{N}.nlp.json`——**sidecar 契約已定型 [定]（r18-resume-nlp 落地）**：`{chapter, source_lang, analyzer_id, schema_version, source_digest, segments:[{index, tok[], pos[], ner[]}], lexical_evidence:{nouns:[{surface, occurrence_count}], entities:[{surface, label, occurrence_count}]}}`（見 `.trellis/spec/backend/flow-diagrams.md` 附錄）。**v9：sidecar = 衍生投影，V1 schema 不遷移**
- 句子切分目前是 regex（`ingest/segmenter.py:25` `_SENT_SPLIT`）+ 字數上限 `max_chars_per_segment`（1200），非 HanLP EOS；v9 的 `--sentence` 定位用現有 segment_ref（`ch{N}-text{M}`，沿 review_loop.py:751），**不綁 EOS**

### 真實資料考古（state/ 實檔，2026-08-11）
- state/ 現存 4 本真實書：`美人課長_お仕置きゲーム`（glossary.db 213 條：ok 200 / conflict 13）、`全人類…_下`（6 個 reviews/）、`那些年`（36 章大書、無 review）、另有 1 本
- **真實 nlp json（sample_ja/nlp/ch0.nlp.json）是舊 key `aggregate`（`nouns[].term/count`），非新 `lexical_evidence`** → 格式漂移實錘；sidecar 契約落地後，無 `schema_version` 的舊檔自動視為缺失重跑（不靜默注入、不主動刪）
- **4 本真實書全部無 nlp/ 目錄**（只有 sample_ja 有）——補跑需求（T01）實錘
- review 產物兩層：書根 `report.json`（summary/open_conflicts/consistency_issues）+ `reviews/review-<ts>/result.json`（review_id / reviewed_content_digest / issues[] / changes[] / summary 計數）
- **已知 bug（規劃期確認，T01 已收）**：
  1. 舊檔 key `aggregate` vs code 讀 `lexical_evidence` → 舊檔靜默退化不注入（orchestrator.py:372 → 現 `_load_lexical_evidence` :372-390 委託 sidecar 校驗）
  2. 已初始化書重跑 `prepare --nlp` 直接 return；nlp manifest 標註前落盤 → 崩潰無重試（現續跑分支 :540-546 已補跑）

### glossary.db 真實範圍（**per-book，主上已確認 + 考古實錘**）
- `glossary.db` 位於**書根** `state/<book>/glossary.db`（runstore.py:150-191）——**每書一本，非全域**
- extractor：翻譯流程中從原文抽詞、**target 來自 LLM 建議**，寫入 glossary.db + term_conflicts（extractor.py:119-169,252-314；store.py:380-449）
- **治理規則**：NLP/LLM 猜測不得直接寫 glossary SSOT（r18-seed-glossary 決策）；glossary.db 的 target mapping 只由人工確認/seed 詞表/人工 refine 寫入。**v9：correction ledger 也不觸 glossary store**（§不變契約）

## 子任務分解（9 個 child tasks，v9 映射 2026-08-12；T09 於 2026-08-12 拆分移交新增）

> **v9 對任務樹的影響（2026-08-12，方向糾正後重新映射）**：v3 的「TSV source
> lexicon + prepare-nlp-set 人工確認 + freeze + HanLP dict 注入重標註」整條
> 機械已被 v9 的「correction ledger + LLM 自動修正 + confidence 門檻」取代。
> 對應 child 任務重新映射如下；各 child prd.md 已同步（舊 v3 內容標
> DEPRECATED appendix，不刪）。

```
T01 08-10-r18-resume-nlp      [定] sidecar 契約（schema_version/digest/analyzer id）+ 補跑 —— 已落地，v9 不動（sidecar 仍 V1 投影）
T02 08-10-nlp-config-params   config.yaml nlp: 區段 —— 已落地（2026-08-12）；v9 另需 confidence_upper/refine_tier/refine_batch_size 三 key（T03 擴充）
T03 08-10-glossary-llm-loop   ★ v9 主體（in_progress）：correction ledger + LLM 修正 POS/NER + overlay 重建（translator 吃標注移交 T09，2026-08-12 定案 A）
T04 08-10-nlp-sentence-split  HanLP EOS 句界（可延後，不綁 v9 首版；--sentence 用現有 segment_ref）
T05 08-11-nlp-lexicon         ★ RE-SCOPE：correction ledger 資料層模組（pos.json/ner.json 讀寫/upsert/revision/confidence）；原 source-lexicon.tsv 職責作廢（v3 專屬）
T06 08-11-prepare-nlp-cmd     ★ RE-SCOPE：prepare-nlp 命令 v9（HanLP + LLM pos 修正 + ledger 寫入 + overlay 重建 + dict_tags 投影）；原 glossary.db 錨點同步作廢（v3 專屬）
T07 08-11-prepare-nlp-set     ✗ DEPRECATED：TSV set 命令整個作廢（v9 無人工 set 流程；低 confidence 走 review-nlp --show-low + COMMENT 機制）
T08 08-11-prepare-nlp-review  ★ RE-SCOPE：review-nlp 命令（pos+ner refine + 範圍 --chapter/--sentence/--paragraph + --confidence 覆蓋 + --show-low）
T09 08-12-translator-nlp-consume ★ NEW：translator 直接吃 overlay 後 nlp 標注（$nlp_annotations 區塊 + system 規則 + orchestrator 接線；無 sidecar 退化）
```

- **依賴順序（DAG）**：T01/T02/T03 可各自獨立並行（T03 無前置，v9 主體）；T05
  可並行（ledger 資料層）；T06 必等 T01/T02/T03/T05；T08 必等 T05 + T01；T04 可
  延後；T07 不實作（DEPRECATED）；**T09 依賴 T03 的 `apply_pos_ner_overlay`
  契約（管線骨架可先行，overlay 整合驗證等 T03 完成，T09 implement Gate C）**；
  meta 整合在命令層完成後（Oracle review 2026-08-11 釐清：非硬序列）。
- 既有 08-10 弱相關任務：`08-10-glossary-honorific-support`（敬稱資料治理）、
  `08-10-honorific-keepstyle-fix`（prompt/agent 層，T03 原父任務）、
  `08-10-r18-seed-glossary`（seed 詞表 → glossary.db，間接資料上下游）。

## Requirements（v9，2026-08-12 定稿）

- **a. 命令拆分**：新增獨立命令 `prepare-nlp` / `review-nlp`（現 `prepare --nlp` 保留並存）
- **b. `prepare-nlp` 職責**：HanLP tok/pos/ner per chapter（現有 runner 邏輯不改）→
  LLM 全書自動修正 POS（**filter kind=pos**，Oracle #4）→ 套用規則寫入 correction
  ledger（conf ≥ 門檻自動寫、低 conf 留 ledger 帶 key）→ **確定性 overlay 重建
  sidecar**（消 LLM 重跑隨機，Oracle #5）。冪等（兩層，Oracle review
  2026-08-12）：HanLP 層 digest 未變 → 跳過重標註；**LLM refine 層以
  per-chapter refine provenance 判斷（非 digest）——既有有效 sidecar 未跑過
  refine 仍須完成全書 LLM pass**。
  - **不做（v3 舊職責作廢）**：glossary.db 錨點同步、source-lexicon.tsv、freeze、
    HanLP dict 注入重標註、清空 nlp/ 全量重建——這些屬 v3 方向，見 Appendix A。
    dict_tags 投影（word→tag 純映射）仍由 T06 從 ledger 生成（Oracle #2），但那是
    給 HanLP 的**輔助投影**，不是修正主通道。
- **c. `review-nlp`（逐章/逐句/逐段，LLM 修 pos+ner）**：範圍 `--chapter N` /
  `--sentence S`（segment_ref `ch{N}-text{M}`）/ `--paragraph P`（章內 text_segments
  連續塊，沿 _pack_contiguous 包裝）可組合，缺省全書；`--confidence X` 覆蓋 config
  門檻；`--show-low` 掃 ledger 列低 confidence 條目（COMMENT 機制轉主上 review）；
  流程：載入範圍 chapters → refine → apply_fixes → 印 diff（from→to + confidence +
  comment + occurrence）。
- **d. translator 直接吃 nlp 標注**（定案 B）：**> T09 owns
  （08-12-translator-nlp-consume，2026-08-12 定案 A 拆分移交）**——`_call_batch`
  加 `nlp_annotations: str | None`（**render 後字串；T03 §3.3 早期 list[dict]
  已由 T09 design §2.2 取代**）；user prompt 加 `$nlp_annotations` 區塊
  （【專有名詞對照表】後、【前文譯文】前）；system 規則**僅有標注時動態加入**
  （T09 design §2.1）；orchestrator 翻譯步驟載入 overlay 後標注（無 sidecar
  → None 原路退化，向後相容）。細節以 T09 prd/design/implement 為準。
- **e. 閉環收斂**：主上確認譯文正確 → 停；一輪 review-nlp 後無新修正（ledger
  revision 無變化）→ 停；同 target+occurrence 連續 2 輪修正建議相同但主上仍不
  滿意 → 停，主上人工裁定。
- **f. config.yaml**：nlp 區段加 `confidence_upper: 0.9`（default 門檻，review-nlp
  可 `--confidence` 覆蓋）/ `refine_tier: strong` / `refine_batch_size: 20`；
  NlpConfig（config.py:172-184）擴充三欄位。

## Constraints（v9）

- 不引進新 NLP 引擎、不訓練/微調模型（授權 + 成本）——**HanLP 模型授權 CC BY-NC-SA 4.0（僅研究用途），不得引入訓練/微調**
- **C1-C6（見上表）**：cloud LLM、HanLP 標注僅初始值、主上只看 ZH 譯文、LLM 不審譯文、fixer 全自動、低 confidence 走 COMMENT 機制
  - **Oracle review 2026-08-12 修正（C1 保證方式）**：`refine_tier: strong` 是
    **tier（品質等級），不是 provider**——tier 不等於「一定是 cloud LLM」。
    C1（cloud LLM）的保證是**操作前提**：`config.yaml` 的 `llm.provider` 須為
    cloud provider（deepseek/openai/openrouter/gemini 等），**非** ollama/vllm
    本地；smoke 驗證（Oracle #6）實跑真實 provider 確認。文件不得再以
    `refine_tier` 隱含 cloud 保證。
- 治理合規：**correction ledger 是修正 SSOT**；sidecar/投影皆衍生（確定性重建）；**ledger 不觸 glossary store**（glossary.db 仍 SSOT，只由 extractor/refine/resolve/seed 寫入）
- sidecar **V1 schema 不遷移**：confidence/provenance 留 ledger，不寫 sidecar（Oracle #1）
- fix 必帶 **occurrence**（chapter/segment/token + from-match 驗證）；僅 scope=global 升 dict_tags 投影（Oracle #3）
- LLM 輸出契約：JSON schema 化（prepare-nlp 的 fixes[] / review-nlp 同）；`_ask_json` parse 失敗回退預設值不中斷（Agent 契約）
- translator 對齊保證不破（等長數組 + 逐段兜底，translator.py:61-64,107-123）；無 sidecar → nlp_annotations=None 原路退化
- 字典 key 正規化與 glossary matcher 同（NFKC + casefold）

## Acceptance Criteria（v9）

- [ ] `prepare-nlp` 命令存在：HanLP 標注 → LLM 修正 POS（kind=pos）→ ledger pos.json 寫入（revision+1、occurrence 定位、from-match 驗證）→ overlay 重建 sidecar
- [ ] confidence ≥ 門檻（config 或 `--confidence`）→ 自動寫 ledger + overlay 套用；< 門檻 → 留 ledger 帶 key 不套用
- [ ] `review-nlp` 支援 `--chapter N` / `--sentence S`（segment_ref）/ `--paragraph P`（連續塊）範圍組合 + `--confidence X` 覆蓋 + `--show-low` 掃 ledger
- [ ] `translate` 後譯文與 nlp 標注掛鉤：translator prompt 含標注區塊；無 sidecar 書向後相容不破（**> 由 T09 驗收：08-12-translator-nlp-consume**）
- [ ] sidecar V1 schema 不遷移（無 confidence 欄位）；ledger 帶完整 provenance（from/confidence/comment/source/updated_at）
- [ ] 重跑冪等（兩層）：HanLP 層 digest 未變跳過重標註；LLM refine 層
      per-chapter provenance 判斷（非 digest）；ledger revision 確定性；
      overlay 重建後同標注同輸出
- [ ] glossary.db 零變動（ledger 不觸 store；extractor/refine/seed 行為不變）
- [ ] 真 HanLP + 真 provider smoke（Oracle #6）：真實單章、單一 span POS 修正 → overlay → 捕獲 prompt → live smoke
- [ ] meta 連結：9 個 child tasks 掛接完成，依賴順序寫入 child artifacts（T06 必等 T01/T02/T03/T05；T08 必等 T05+T01；T07 DEPRECATED；**T09 依賴 T03 overlay 契約**）；EOS 句界可延後
- [ ] 既有 08-10 任務的 prd 決策不被違背（尤其 r18-seed-glossary 的 SSOT 治理、honorific-keepstyle-fix 的 prompt 契約）

## Out of Scope（v9）

- POS 模型訓練/微調、更換 NLP 引擎
- LLM 審 ZH 譯文（C4，主上自己看）
- correction ledger 直接寫 glossary.db（全域禁止；glossary 仍只由既有通道寫入）
- source-lexicon.tsv / prepare-nlp-set / freeze / HanLP dict 注入重標註（v3 方向，作廢，見 Appendix A）
- 敬稱治理（屬 08-10-honorific-keepstyle-fix / glossary-honorific-support）
- 全書翻譯審校（現行 review 命令）不改動
- EOS 句界整合（→ T04，可延後；`--sentence` 用現有 segment_ref）

## Open Questions

- 無進行中開放題（Q1-Q6 已 v3 定案，與 v9 方向不符者已於 Appendix A 標記作廢；
  v9 三定案見 §核心模型）。殘餘設計細節見 design.md、T03 research 意圖原典與
  `.trellis/spec/backend/flow-diagrams.md`。

---

## Appendix A（DEPRECATED，2026-08-12）：v3 舊方向全文

> **本附錄為 v3 方向完整保留（決策軌跡，不刪）**。v3 已於 2026-08-12 主上第三次
> 方向糾正時作廢，被 v9（§核心模型）取代。**任何未來 AI session 讀到本附錄時
> 必須知道：這是歷史方向，不是現行設計**；現行設計見本文檔主體與
> `08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`。
>
> v3 作廢原因（一句話）：主上要的是「**LLM 自動修正標注 + translator 直接吃**」，
> 不是「人工 review → set → freeze → dict 注入重標註」的資料清理循環
> （見 research 意圖原典 §0.3 第三次糾正 + §1 v3 行）。

### v3 Goal

為無 NLP 背景的使用者建立「NLP 標註 → LLM 候選 → 人工覆寫（set）→ freeze → 錨點增量同步 → dict 注入全量重標註」的資料清洗循環。命令家族：`prepare-nlp` / `prepare-nlp-review` / `prepare-nlp-set`（原計畫的 `glossary-set` 已砍——glossary.db 寫入走 `prepare-nlp` 錨點同步 + 既有通道，見 v3 Requirements d2），取代現行 `prepare --nlp` 單一入口。

**v3 Why（第一性）**：現行 `prepare --nlp` 是單一入口、結果不可人工介入、分詞品質無法迭代。目標不是「更好的模型」，而是「讓無 NLP 背景的人能透過一個 review→set→freeze→重標註循環，逐步把斷詞品質洗乾淨」——這是資料科學的 data cleaning loop，不是 LLM 自動閉環（主上定調，見 `08-10-T03-glossary-llm-loop/prd.md` §高熵上下文：審核者是人工，glossary.db 是清理成果 SSOT，dump 資產是機器可讀出口，HanLP dict 注入讓成果反哺斷詞）。

### v3 核心模型（主上 + Oracle 審查定案）

**兩個不可互相 materialize 的 SSOT：**
- **SSOT #1 source lexicon**（`state/<book>/source-lexicon.tsv`，僅原文側：哪些詞、什麼詞性）→ 控制 NLP 分詞；可凍結、每輪迭代更新
- **SSOT #2 glossary.db**（source→target 翻譯對照，含人工 refine / seed / extractor 決策）→ **不可重建**，只由既有通道（extractor/refine/resolve/seed）寫入

**HanLP dictionary 是兩者的唯讀投影**（global 資產 ∪ per-book 凍結 lexicon）；nlp/ch*.json sidecar 才是可丟棄派生產物，每輪全量重建。

```
[prepare-nlp-review] LLM 逐章讀 nlp json → 候選（不 patch json；取證另存可丟棄 nlp-review/）
        │            （只處理原文詞性/斷詞層：名詞/人名/敬稱/動詞/形容詞，不含翻譯）
        ▼
[prepare-nlp-set] 主上確認詞條（source-lexicon.tsv：pending→confirmed）── 永不寫 glossary.db；可 freeze
        │ （可反覆 review→set 循環；freeze = 一輪版本凍結，可解凍進下一輪）
        ▼
[prepare-nlp] 重標註：nlp/ 全量重建（dict = global 資產 ∪ 凍結 lexicon）；glossary.db 只做**錨點增量同步**（不清庫、不刪既有 target）
        ▼
        └──► 回 review 下一輪（循環只改善斷詞品質；翻譯對照只增不改不刪）
```

**v3 glossary.db 同步規則（主上定案：只增不刪、冪等、任何書可跑）**：`prepare-nlp` 把凍結 set 的 noun/person/honorific 以 **source-anchored 錨點**（target 空）upsert 進 glossary.db——`upsert_term` 天生保留語意（store.py:380-437）：新 source 才 insert；既有 target 相同 → unchanged；不同 → conflict 保留舊值。**既有 extractor/人工 target 永不覆蓋、永不刪除**。契約小改：`upsert_term` 加「existing.target 為空 → 直接填充不記 conflict」規則（僅影響錨點，現有庫無空 target 條目、零影響）。verb/adj 僅進 dict。
**v3 寫入權治理（Oracle review 2026-08-11 釐清）**：一般 target mapping **僅由既有通道（extractor/refine/resolve/seed）寫入**；**唯一受限例外**——`prepare-nlp` 可寫 frozen noun/person/honorific 的**空 target source-anchor**，且必須遵守逐條守則（insert / empty-merge / **nonempty-SKIP**）。此例外不得擴大。

### v3 子任務分解（8 個 child tasks，全數掛接 2026-08-11）

```
T01 08-10-r18-resume-nlp      [定] sidecar 契約（schema_version/digest/analyzer id）+ 補跑 —— 已落地（v9 仍有效）
T02 08-10-nlp-config-params   config.yaml nlp: 區段（token_mtl/token_eos + 模型覆寫）—— 已落地（2026-08-12）（v9 仍有效，另擴三 key）
T03 08-10-glossary-llm-loop   每書 glossary dump → assets/{lang}.json 併集 → HanLP dictionary C 通道（v9：re-scope 為 ledger 主體）
T04 08-10-nlp-sentence-split  HanLP EOS 句界（可延後）（v9 仍有效，不綁首版）
T05 08-11-nlp-lexicon         source-lexicon.tsv 讀寫模組 + upsert_term「空 target 填充」契約小改（v9：re-scope 為 ledger 資料層）
T06 08-11-prepare-nlp-cmd     prepare-nlp 命令：重建標註 + dict 組裝 + 錨點同步（v9：re-scope，去掉錨點同步）
T07 08-11-prepare-nlp-set     prepare-nlp-set 命令：TSV list/confirm/freeze/unfreeze 薄 CLI（v9：DEPRECATED 不實作）
T08 08-11-prepare-nlp-review  prepare-nlp-review 命令：LLM 候選 → lexicon pending（v9：re-scope 為 review-nlp）
```

### v3 Requirements（主上計畫 a–f + 已定案決策，全部 DEPRECATED）

- **a. 命令拆分**：fork 現行 `prepare` / `prepare --nlp` 為獨立命令 `prepare-nlp`
- **b. `prepare-nlp` 職責**：句子切分 + 產出 tok/pos/NER json 到 `nlp/ch*.json`；接受 HanLP dictionary 注入重標註；**全量重建語意**（清空 nlp.json；glossary.db 只做錨點增量同步，**不清庫**——Oracle P0-2 修正）
  - **v3 glossary.db「何時重建」張力軌跡（2026-08-11，完整裁決過程）**：
    1. 主上問「When to re-generate glossary.db？」→ v2 答「不重建」（SSOT #2 不可重建）→ 主上選 B + 要求 `prepare-nlp` 重建 glossary
    2. 提 X1 錨點方案（frozen lexicon 以空 target 錨點增量同步）→ 主上原話：「**A or B, I can accept no delete glossary.db. But I don't think your pipeline or workflow are fitting.**」——質疑流程適配性
    3. 對抗性檢查：若採「全量清空重建」→ 會刪真實翻譯決策（extractor 的 LLM target、人工 refine、seed 固定對照——均**不可由 set 重建**）→ 否決全量；主上接受
    4. **最終定案「只增不刪、冪等、任何書可跑」**：錨點同步用 `upsert_term` 天生保留語意（store.py:380-437 三路徑實錘）+ 契約小改「existing.target 空 → 直接填充」（store.py:428 前加判斷；現有庫無空 target 條目 → 零影響）
    5. **四通道時序表**（glossary.db 寫入全貌）：翻譯流程 extractor → 人工/半自動 refine → 人工 resolve → seed；`prepare-nlp` 錨點是**唯一例外**
    6. **防線**：未來若有人提「清空重建 glossary.db」→ 引用 Oracle P0-2 否決
- **c. `prepare-nlp-review`（逐章，LLM 只讀不寫 json，source-side only）**：逐章讀 nlp.json 產出候選覆寫清單（名詞/人名/敬稱/動詞/形容詞）；不直接修正 nlp json；候選導向 `prepare-nlp-set`
- **d. `prepare-nlp-set`**：主上覆寫/確認候選詞條（source-side 詞性層）；**永不直接寫 glossary.db**；可 freeze
- **Q5 已決（A：候選直接進 set 檔）**：`prepare-nlp-review` 候選**直接寫入 source-lexicon.tsv** 標記 `pending`；`prepare-nlp-set` 只需過濾確認（保留/砍掉/改類別）轉 `confirmed`；freeze 只認 confirmed
- **Q3 已決（C：TSV 純文字檔 + 薄 CLI）**：set 檔 = `state/<book>/source-lexicon.tsv`（**nlp/ 之外**，防被重建清空；Oracle P0-1），每行 `詞<TAB>型別<TAB>狀態`（型別：名詞/人名/敬稱/動詞/形容詞；狀態：pending/confirmed）；CLI 只做 `list` / `confirm` / `freeze`；可直接開檔編輯（git diff 乾淨）
- **d2. 已砍（Oracle 審查）**：原 `glossary-set` 命令刪除——glossary.db 寫入走 `prepare-nlp` 的**錨點增量同步** + 既有通道（extractor/refine/resolve/seed）；lexicon 不得以空 target 卡住 extractor（upsert_term conflict 陷阱，store.py:411-435 → 以「空 target 填充規則」化解）
- **Q4 已決（覆寫作用層 = HanLP dictionary C 通道，無 post-hoc patch）**：與 Q1 同次定案（主上「B, but like prepare-nlp-set」裁決）：修正/覆寫作用在 **HanLP dictionary 注入通道**（C 通道，global 資產 ∪ per-book 凍結 lexicon 的唯讀投影），**無 json patch 層**——set 確認的詞 → freeze → 重跑 `prepare-nlp` 時 dict 注入 → HanLP 重新標註；理由：重標註是 HanLP 正軌、修正機制與 Q1 一致（非 patch）、不違反「模型猜測不升格 SSOT」；Q6 兩層作用域（global 基底 + per-book 覆寫）亦由此通道承載
- **e. 閉環**：review → set confirm → freeze → 重跑 `prepare-nlp`（nlp/ 全量重建 + glossary.db 錨點增量同步，**不清庫、不刪既有 target**）→ 回 review；翻譯 target 由現有 extractor 在翻譯時填充
- **f. 資料清洗循環**：循環只改進 **NLP 斷詞品質**（source lexicon）；翻譯對照（glossary.db）不在此循環內重建
- **Q6 已決（C：兩層作用域）**：global 資產（跨書共享詞，per-language，glossary-llm-loop 專屬寫入）+ per-book lexicon 覆寫層；dict = **唯讀投影**；**per-book set 不回寫全域資產**（假同步，禁止）
  - **前提錯誤軌跡（主上指正 + 考古修正，2026-08-11）**：初版 Q6 問「清空重建作用域」時，我誤設前提「glossary.db 是跨書全域 SSOT」→ 主上指正「**you should dig into repo first, and filter out suck questions**；`glossary.db` is book scope」→ 收回 Q6、派 exp-3 深挖 state 實檔 → **考古實錘：`glossary.db` 在書根 `state/<book>/glossary.db`（runstore.py:150-191，實錘 213 條/書），每書一本、非全域** → Q6 以正確前提重定案 C（db 本就 per-book，清空重建僅 per-book 天然安全）。
  - **方法論教訓（主上明示）**：提問前先考古（dig into repo first），用證據過濾「suck questions」——假設必須先驗證再問，不得以未驗證前提提問。
- **Q1 已決（LLM 只讀不寫 json，修正 = dict 注入重標註）**：主上推翻團隊推薦 A（只修句界+名詞/人名/tok boundary）與原計畫 B（全量重寫 tok/pos/NER patch），裁決：① LLM 逐章 review nlp.json（只讀）② 產出候選（名詞/人名/敬稱/動詞/形容詞）導向 set ③ **No nlp json fix** ④ 全章節 review 完重跑 `prepare-nlp` 以更新 dict 重標註。理由軌跡：首席架構師對抗性攻擊「tok/pos 全量重寫是偽需求——POS tag 無消費端（下游只消費 nouns/entities/tok boundary）、LLM 對 POS 不可靠、貴且會幻覺 tag」；geju 重定義為**術語/實體錨定循環**；主上「No json fix」把修正機制鎖死在**重標註（HanLP 正軌）非 patch**，天然合規「模型猜測不得直接寫 SSOT」（08-10-r18-seed-glossary 治理鐵則）
- **Q2 已決（分型別歸宿，後經 Oracle P0-2 收斂）**：原始定案 C——**名詞/人名/敬稱** → 人工確認後自動寫入 glossary.db（source 錨定；衝突進 term_conflicts）**且**進 HanLP dict；**動詞/形容詞** → 僅進 dict 資產、**不進 glossary.db**（glossary 是 source→target 翻譯術語庫，文法詞沒有翻譯映射，寫入會污染術語表）。隨即主上再確認「prepare-nlp-set 永不直接寫 glossary.db——你人工確認的權威在 set，寫入權在專用命令」；Oracle P0-2 最終收斂：`glossary-set` 命令砍掉，glossary.db 寫入改走 `prepare-nlp` 的**錨點增量同步** + 既有通道（extractor/refine/resolve/seed），lexicon 不得以空 target 卡住 extractor（upsert_term conflict 陷阱，store.py:411-435 → 以「空 target 填充規則」化解，見 d2）

> **v3 vs v9 關鍵分歧（對照表，防止誤讀）**：

| 面向 | v3（DEPRECATED） | v9（CURRENT） |
|---|---|---|
| 修正主通道 | HanLP dict 注入重標註 | correction ledger + overlay 重建 sidecar |
| 人工介面 | prepare-nlp-set（TSV confirm/freeze） | review-nlp --show-low（COMMENT 機制）|
| LLM 角色 | 產候選（只讀 nlp json）| 自動修正寫 ledger（pos）+ refine（pos/ner）|
| translator | 不觸發 nlp | 直接吃 overlay 後標注 |
| SSOT | 雙源（TSV lexicon + glossary.db）| 單一 correction ledger（sidecar = 投影）|
| glossary.db | 錨點增量同步（唯一例外）| 完全不觸 |
| config | token_mtl/token_eos | + confidence_upper/refine_tier/refine_batch_size |

### v3 Constraints / Acceptance Criteria / Out of Scope

> 與 v9 重疊者已併入本文檔主體（Constraints / Acceptance Criteria / Out of
> Scope 均為 v9 版）。v3 專屬的 acceptance（TSV roundtrip、freeze、錨點同步、
> dict 注入「クリトリス」不再切散等）隨命令作廢而失效，保留在
> `08-11-T05-nlp-lexicon/prd.md`、`08-11-T06-prepare-nlp-cmd/prd.md`、
> `08-11-T07-prepare-nlp-set/prd.md`、`08-11-T08-prepare-nlp-review/prd.md` 的
> DEPRECATED appendix 中，不再重複。
