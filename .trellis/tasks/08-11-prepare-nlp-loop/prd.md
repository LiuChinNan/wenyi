# prepare-nlp 命令家族與資料清洗循環（meta task PRD）

> Meta task: `08-11-prepare-nlp-loop`。本檔是需求與決策的 SSOT（why + 定案軌跡）；
> 命令架構與資料契約細節見 `design.md`；執行分解見 `implement.md`；
> 流程圖與狀態機見 `.trellis/spec/backend/flow-diagrams.md`（研究期 `research/flow-diagrams.md`
> 已於 2026-08-11 併入 spec，原路徑失效）。
> 子任務：8 個（T01-T08），見 §子任務分解。

## Goal

為無 NLP 背景的使用者建立「NLP 標註 → LLM 候選 → 人工覆寫（set）→ freeze → 錨點增量同步 → dict 注入全量重標註」的資料清洗循環。命令家族：`prepare-nlp` / `prepare-nlp-review` / `prepare-nlp-set`（原計畫的 `glossary-set` 已砍——glossary.db 寫入走 `prepare-nlp` 錨點同步 + 既有通道，見 Requirements d2），取代現行 `prepare --nlp` 單一入口。

**Why（第一性）**：現行 `prepare --nlp` 是單一入口、結果不可人工介入、分詞品質無法迭代。
目標不是「更好的模型」，而是「讓無 NLP 背景的人能透過一個 review→set→freeze→重標註
循環，逐步把斷詞品質洗乾淨」——這是資料科學的 data cleaning loop，不是 LLM 自動閉環
（主上定調，見 `08-10-T03-glossary-llm-loop/prd.md` §高熵上下文：審核者是人工，glossary.db
是清理成果 SSOT，dump 資產是機器可讀出口，HanLP dict 注入讓成果反哺斷詞）。

## 核心模型（主上 + Oracle 審查定案）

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

**glossary.db 同步規則（主上定案：只增不刪、冪等、任何書可跑）**：`prepare-nlp` 把凍結 set 的 noun/person/honorific 以 **source-anchored 錨點**（target 空）upsert 進 glossary.db——`upsert_term` 天生保留語意（store.py:380-437）：新 source 才 insert；既有 target 相同 → unchanged；不同 → conflict 保留舊值。**既有 extractor/人工 target 永不覆蓋、永不刪除**。契約小改：`upsert_term` 加「existing.target 為空 → 直接填充不記 conflict」規則（僅影響錨點，現有庫無空 target 條目、零影響）。verb/adj 僅進 dict。
**寫入權治理（Oracle review 2026-08-11 釐清，消除與「只由既有通道寫入」的互斥）**：一般 target mapping **僅由既有通道（extractor/refine/resolve/seed）寫入**；**唯一受限例外**——`prepare-nlp` 可寫 frozen noun/person/honorific 的**空 target source-anchor**，且必須遵守逐條守則（insert / empty-merge / **nonempty-SKIP**）。此例外不得擴大（不得寫非 frozen 條目、不得寫非空 target、不得刪改既有 target）。

## Background（已確認事實，file:line 證據）

### 現況：命令面
- CLI 為 Typer（`trans_novel/cli.py:98`）：translate / prepare / review / polish / qa / status / report / assemble / glossary(list|conflicts|resolve|refine)
- 唯一 NLP 入口：`prepare --nlp`（cli.py:565-569）；translate、run_all 皆不觸發 nlp
- `prepare-nlp` / `prepare-nlp-set` / `prepare-nlp-review` / `glossary-set` 程式碼不存在（grep 零命中，2026-08-11 規劃期；現由本 meta 子任務分解實作）

### 現況：NLP 管線
- HanLP 2.1.x + torch（zh/ja 各一 MTL 模型，`nlp/runner.py:19-22`）；lazy load + 進程內單例 `_PIPE_CACHE`（runner.py:35,66-79）；模型授權 CC BY-NC-SA 4.0（僅研究用途，runner.py:6-7）
- 呼叫鏈：`prepare --nlp` → `_run_nlp_annotate`（orchestrator.py:608-641；續跑分支 :540-546；PDF 續跑 `_resume_nlp_annotate` :643-661）→ `HanLPRunner.run_document`（runner.py:141-178）→ `parse_segment`（tok/pos/ner）→ `aggregate_chapter`（名詞/NER 聚合 top 50）
- 產物：`state/<book>/nlp/ch{N}.nlp.json`——**sidecar 契約已定型 [定]（r18-resume-nlp 落地）**：`{chapter, source_lang, analyzer_id, schema_version, source_digest, segments:[{index, tok[], pos[], ner[]}], lexical_evidence:{nouns:[{surface, occurrence_count}], entities:[{surface, label, occurrence_count}]}}`（見 `.trellis/spec/backend/flow-diagrams.md` 附錄）
- 句子切分目前是 regex（`ingest/segmenter.py:25` `_SENT_SPLIT`）+ 字數上限 `max_chars_per_segment`（1200），非 HanLP EOS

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
- glossary-llm-loop 的「多書同語言併集」= 每書各自 dump → assets/glossary/{lang}.json 併集（T03 design.md §）
- extractor：翻譯流程中從原文抽詞、**target 來自 LLM 建議**，寫入 glossary.db + term_conflicts（extractor.py:119-169,252-314；store.py:380-449）
- 快照注入：`_chapter_term_snapshot` 批間刷新；`glossary_scope: chapter/full`（config.py:151）
- **治理規則**：NLP/LLM 猜測不得直接寫 glossary SSOT（r18-seed-glossary 決策）；glossary.db 的 target mapping 只由人工確認/seed 詞表/人工 refine 寫入——**唯一例外為 `prepare-nlp` 的空 target source-anchor 錨點同步**（見核心模型寫入權治理，frozen noun/person/honorific，逐條守則）。

## 子任務分解（8 個 child tasks，全數掛接 2026-08-11）

```
T01 08-10-r18-resume-nlp      [定] sidecar 契約（schema_version/digest/analyzer id）+ 補跑 —— 已落地
T02 08-10-nlp-config-params   config.yaml nlp: 區段（token_mtl/token_eos + 模型覆寫）—— 已落地（2026-08-12）
T03 08-10-glossary-llm-loop   每書 glossary dump → assets/{lang}.json 併集 → HanLP dictionary C 通道
T04 08-10-nlp-sentence-split  HanLP EOS 句界（可延後）
T05 08-11-nlp-lexicon         source-lexicon.tsv 讀寫模組 + upsert_term「空 target 填充」契約小改（命令層地基）
T06 08-11-prepare-nlp-cmd     prepare-nlp 命令：重建標註 + dict 組裝 + 錨點同步
T07 08-11-prepare-nlp-set     prepare-nlp-set 命令：TSV list/confirm/freeze/unfreeze 薄 CLI
T08 08-11-prepare-nlp-review  prepare-nlp-review 命令：LLM 候選 → lexicon pending
```

- T05-T08 是命令層分解（對應 implement.md Phase 1-4 的模組化拆法）；T01-T04 是上游能力。
- **依賴順序（DAG）**：T01/T02/T03/T05 可各自獨立並行（T02/T03/T05 無前置）；T06 必等 T01+T02+T03+T05；T07 必等 T05；T08 必等 T05+T01；T04 可延後；meta 整合在命令層完成後（Oracle review 2026-08-11 釐清：非硬序列）。
- 既有 08-10 弱相關任務：`08-10-glossary-honorific-support`（敬稱資料治理）、`08-10-honorific-keepstyle-fix`（prompt/agent 層，T03 原父任務）、`08-10-r18-seed-glossary`（seed 詞表 → glossary.db，間接資料上下游）。

## Requirements（主上計畫 a–f + 已定案決策）

- **a. 命令拆分**：fork 現行 `prepare` / `prepare --nlp` 為獨立命令 `prepare-nlp`
- **b. `prepare-nlp` 職責**：句子切分 + 產出 tok/pos/NER json 到 `nlp/ch*.json`；接受 HanLP dictionary 注入重標註；**全量重建語意**（清空 nlp.json；glossary.db 只做錨點增量同步，**不清庫**——Oracle P0-2 修正）
  - **glossary.db「何時重建」張力軌跡（2026-08-11，完整裁決過程）**：
    1. 主上問「When to re-generate glossary.db？」→ v2 答「不重建」（SSOT #2 不可重建）→ 主上選 B + 要求 `prepare-nlp` 重建 glossary
    2. 我提 X1 錨點方案（frozen lexicon 以空 target 錨點增量同步）→ 主上原話：「**A or B, I can accept no delete glossary.db. But I don't think your pipeline or workflow are fitting.**」——質疑流程適配性
    3. 對抗性檢查：若採「全量清空重建」→ 會刪真實翻譯決策（extractor 的 LLM target、人工 refine、seed 固定對照——均**不可由 set 重建**）→ 否決全量；主上接受
    4. **最終定案「只增不刪、冪等、任何書可跑」**：錨點同步用 `upsert_term` 天生保留語意（store.py:380-437 三路徑實錘：新 source 才 insert、target 相同 unchanged、不同 conflict 保留舊值）+ 契約小改「existing.target 空 → 直接填充」（store.py:428 前加判斷；現有庫無空 target 條目 → 零影響）→ 既有 extractor/人工 target 永不覆蓋、永不刪除
    5. **四通道時序表**（glossary.db 寫入全貌）：翻譯流程 extractor（LLM 從原文抽 source→target 建議 + 衝突處理）→ 人工/半自動 refine（固定譯名）→ 人工 resolve（裁定 conflict）→ seed（固定詞表，r18-seed-glossary）；`prepare-nlp` 錨點是**唯一例外**（僅 frozen noun/person/honorific 的空 target 錨點，逐條守則）
    6. **防線**：未來若有人提「清空重建 glossary.db」→ 引用 Oracle P0-2 否決（不可重建 SSOT + 刪真實決策）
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

## Constraints

- 不引進新 NLP 引擎、不訓練/微調模型（授權 + 成本）——**HanLP 模型授權 CC BY-NC-SA 4.0（僅研究用途），不得引入訓練/微調**
- 治理合規：LLM 候選必須經人工（set）確認才可能進 source lexicon（SSOT #1）；prepare-nlp-set / prepare-nlp-review 永不寫 glossary.db（SSOT #2 只由 extractor/refine/resolve/seed 寫入）
- set/review 只處理原文側（詞性/斷詞），**不產出翻譯 target**；lexicon 不得以空 target 寫入 glossary.db
- source lexicon 存放於 `state/<book>/source-lexicon.tsv`（**nlp/ 之外**，防被重建清空）；freeze = 一輪版本凍結，可解凍（Oracle kill-list：非永久不可修改）
- HanLP dictionary = global 資產 ∪ per-book 凍結 lexicon 的**唯讀投影**（T03 C 通道）；**無 json patch 層**
- nlp/ch*.json 格式契約由 T01 定義（sidecar `[定]`，含 digest 驅動重標註）；舊 `aggregate` key 檔視為缺失重跑
- 重建作用域 = 僅 `nlp/`（sidecar 可丟棄）；glossary.db / chapters / manifest 一律不動
- EOS sentence split 不綁首版命令層（交給 T04，可延後）

## Acceptance Criteria

- [ ] `prepare-nlp` 命令存在，支援 dict 注入全量重建 `nlp/`（含補跑語意依 T01 sidecar 契約）；glossary.db 只做錨點增量同步——**既有 extractor/人工 target 永不覆蓋、永不刪除**（冪等：重跑同 set → unchanged 合併 aliases）
- [ ] `prepare-nlp-review` 逐章讀 nlp.json，產出候選（名詞/人名/敬稱/動詞/形容詞），**不寫回 nlp json**，**不產出翻譯 target**；取證（reason/章節）存可丟棄 `nlp/review-<ts>/`
- [ ] `prepare-nlp-set` 以 source-lexicon.tsv（TSV 3 欄）list/confirm/freeze；confirm 文案明定「只確認原文詞界，不確認譯法」
- [ ] 閉環：freeze → 重跑 `prepare-nlp` → 標註改善可量化（如「クリトリス」命中不再切散）；凍結 set 詞以錨點進 glossary.db，extractor 後續填充 target 不產生衝突
- [ ] 兩層作用域生效：global 資產 ∪ per-book 凍結 lexicon 投影 dict；per-book set 不回寫全域資產
- [ ] 翻譯流程 extractor / refine / seed 寫 glossary.db 行為不破壞（空 target 填充規則僅影響錨點條目）
- [ ] 循環可重入：重跑冪等、斷點續跑契約不破壞；source-lexicon.tsv 永不被命令刪除
- [ ] meta 連結：8 個 child tasks 掛接完成，依賴順序寫入 child artifacts（T06 必等 T01/T02/T03/T05；T07/T08 必等 T05）；EOS 句界可延後
- [ ] 既有 08-10 任務的 prd 決策不被違背（尤其 r18-seed-glossary 的 SSOT 治理、honorific-keepstyle-fix 的 prompt 契約）

## Out of Scope

- POS 模型訓練/微調、更換 NLP 引擎
- LLM 直接 patch nlp json（已定案：不做）
- set/review 產出翻譯 target（已定案：target 走 extractor）
- 整合 translate 主流程（translate 維持不觸發 nlp）
- 敬稱治理（屬 08-10-honorific-keepstyle-fix / glossary-honorific-support）
- 全書翻譯審校（現行 review 命令）不改動
- glossary-set 獨立命令（Oracle 已砍，寫入走錨點同步 + 既有通道）

## Open Questions

- 無進行中開放題（Q1-Q6 結論與理由全數定案且落檔——Q1/Q2/Q4 理由已於 2026-08-11 從規劃對話紀錄復原補寫回本檔；見 §Requirements）；殘餘設計細節見 design.md 與 `.trellis/spec/backend/flow-diagrams.md`
