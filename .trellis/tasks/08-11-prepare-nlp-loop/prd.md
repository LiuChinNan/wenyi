# prepare-nlp 命令家族與資料清洗循環（meta）

## Goal

為無 NLP 背景的使用者建立「NLP 標註 → LLM 候選 → 人工覆寫（set）→ freeze → glossary-set → dict 注入全量重標註」的資料清洗循環。命令家族：`prepare-nlp` / `prepare-nlp-review` / `prepare-nlp-set` / `glossary-set`，取代現行 `prepare --nlp` 單一入口，並作為 meta task 連結既有的 08-10 子任務。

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

**glossary.db 同步規則（主上定案：只增不刪、冪等、任何書可跑）**：`prepare-nlp` 把凍結 set 的 noun/person/honorific 以 **source-anchored 錨點**（target 空）upsert 進 glossary.db——`upsert_term` 天生保留語意（store.py:380-437）：新 source 才 insert；既有 target 相同 → unchanged；不同 → conflict 保留舊值。**既有 extractor/人工 target 永不覆蓋、永不刪除**。契約小改：`upsert_term` 加「existing.target 為空 → 直接填充不記 conflict」規則（僅影響錨點，現有庫無空 條目、零影響）。verb/adj 僅進 dict。

## Background（已確認事實，file:line 證據）

### 現況：命令面
- CLI 為 Typer（`trans_novel/cli.py:98`）：translate / prepare / review / polish / qa / status / report / assemble / glossary(list|conflicts|resolve|refine)
- 唯一 NLP 入口：`prepare --nlp`（cli.py:565-569）；translate、run_all 皆不觸發 nlp
- `prepare-nlp` / `prepare-nlp-set` / `prepare-nlp-review` / `glossary-set` 程式碼不存在（grep 零命中）

### 現況：NLP 管線
- HanLP 2.1.x + torch（zh/ja 各一 MTL 模型，`nlp/runner.py:19-22`）；lazy load + 進程內單例 `_PIPE_CACHE`（runner.py:35,66-79）；模型授權 CC BY-NC-SA 4.0（僅研究用途，runner.py:6-7）
- 呼叫鏈：`prepare --nlp` → `_run_nlp_annotate`（orchestrator.py:579-616）→ `HanLPRunner.run_document` → `parse_segment`（tok/pos/ner，runner.py:81-97）→ `aggregate_chapter`（名詞/NER 聚合 top 50，runner.py:99-127）
- 產物：`state/<book>/nlp/ch{N}.nlp.json`（runstore.py:180-186,269-276），**現行 code 寫** `{chapter, source_lang, model, segments:[{index, tok[], pos[], ner[]}], lexical_evidence:{nouns:[{surface, occurrence_count}], entities:[{surface, label, occurrence_count}]}}`
- 句子切分目前是 regex（`ingest/segmenter.py:25` `_SENT_SPLIT`）+ 字數上限 `max_chars_per_segment`（1200），非 HanLP EOS

### 真實資料考古（state/ 實檔，2026-08-11）
- state/ 現存 4 本真實書：`美人課長_お仕置きゲーム`（glossary.db 213 條：ok 200 / conflict 13）、`全人類…_下`（6 個 reviews/）、`那些年`（36 章大書、無 review）、另有 1 本
- **真實 nlp json（sample_ja/nlp/ch0.nlp.json）是舊 key `aggregate`（`nouns[].term/count`），非新 `lexical_evidence`** → 格式漂移實錘；且實測切詞問題「クリトリ|ス」「と気持|ちよか」——正是要修的分詞品質問題
- **4 本真實書全部無 nlp/ 目錄**（只有 sample_ja 有）——補跑需求（r18-resume-nlp）實錘
- review 產物兩層：書根 `report.json`（summary/open_conflicts/consistency_issues）+ `reviews/review-<ts>/result.json`（review_id / reviewed_content_digest / issues[] / changes[] / summary 計數）
- **已知 bug**：
  1. 舊檔 key `aggregate` vs code 讀 `lexical_evidence`（orchestrator.py:372）→ 舊檔靜默退化不注入（ce73ee7 改名未遷移）
  2. 已初始化書重跑 `prepare --nlp` 直接 return（orchestrator.py:519-521）；nlp manifest 標註前落盤（556-557 vs 579-580）→ 崩潰無重試

### glossary.db 真實範圍（**per-book，主上已確認 + 考古實錘**）
- `glossary.db` 位於**書根** `state/<book>/glossary.db`（runstore.py:150-191）——**每書一本，非全域**
- glossary-llm-loop 的「多書同語言併集」= 每書各自 dump → assets/glossary/{lang}.json 併集（08-10-T03-glossary-llm-loop/design.md:16-20,50-54）
- extractor：翻譯流程中從原文抽詞、**target 來自 LLM 建議**，寫入 glossary.db + term_conflicts（extractor.py:119-169,252-314；store.py:380-449）
- 快照注入：`_chapter_term_snapshot` 批間刷新；`glossary_scope: chapter/full`（config.py:151）
- **治理規則**：NLP/LLM 猜測不得直接寫 glossary SSOT（08-10-r18-seed-glossary 決策）；glossary.db 只由人工確認/seed 詞表/人工 refine 寫入

### 既有 08-10 任務關係（全數 planning 未 start）
```
r18-resume-nlp（sidecar 契約：schema_version+digest+analyzer id；補跑）──► nlp-sentence-split（HanLP EOS 句界）
      │ nlp/ch*.json 格式契約（最核心上游）
      ▼
nlp-config-params（config.yaml nlp: 區段，token_mtl/token_eos + 模型覆寫）
      ▼
glossary-llm-loop（每書 glossary dump → assets/{lang}.json 併集 → HanLP dictionary 注入）
```
- 08-10-glossary-honorific-support：glossary 資料治理（敬稱），弱相關
- 08-10-honorific-keepstyle-fix：prompt/agent 層，無 nlp 依賴
- 08-10-r18-seed-glossary：seed 詞表 → glossary.db；間接資料上下游

## Requirements（主上計畫 a–f + 已定案決策）

- **a. 命令拆分**：fork 現行 `prepare` / `prepare --nlp` 為獨立命令 `prepare-nlp`
- **b. `prepare-nlp` 職責**：句子切分 + 產出 tok/pos/NER json 到 `nlp/ch*.json`；接受 HanLP dictionary 注入重標註；**全量重建語意**（清空 nlp.json + glossary.db 重建）
- **c. `prepare-nlp-review`（逐章，LLM 只讀不寫 json，source-side only）**：逐章讀 nlp.json 產出候選覆寫清單（名詞/人名/敬稱/動詞/形容詞）；不直接修正 nlp json；候選導向 `prepare-nlp-set`
- **d. `prepare-nlp-set`**：主上覆寫/確認候選詞條（source-side 詞性層）；**永不直接寫 glossary.db**；可 freeze
- **Q5 已決（A：候選直接進 set 檔）**：`prepare-nlp-review` 候選**直接寫入 source-lexicon.tsv** 標記 `pending`；`prepare-nlp-set` 只需過濾確認（保留/砍掉/改類別）轉 `confirmed`；freeze 只認 confirmed
- **Q3 已決（C：TSV 純文字檔 + 薄 CLI）**：set 檔 = `state/<book>/source-lexicon.tsv`（**nlp/ 之外，防被重建清空**），每行 `詞<TAB>型別<TAB>狀態`（型別：名詞/人名/敬稱/動詞/形容詞；狀態：pending/confirmed）；CLI 只做 `list` / `confirm` / `freeze`；可直接開檔編輯（git diff 乾淨）
- **d2. 已砍（Oracle 審查）**：原 `glossary-set` 命令刪除——glossary.db 寫入走 `prepare-nlp` 的**錨點增量同步** + 既有通道（extractor/refine/resolve/seed）；lexicon 不得以空 target 卡住 extractor（upsert_term conflict 陷阱，store.py:411-435 → 以「空 target 填充規則」化解）
- **e. 閉環**：review → set confirm → freeze → 重跑 `prepare-nlp`（nlp/ 全量重建 + glossary.db 錨點增量同步，**不清庫、不刪既有 target**）→ 回 review；翻譯 target 由現有 extractor 在翻譯時填充
- **f. 資料清洗循環**：循環只改進 **NLP 斷詞品質**（source lexicon）；翻譯對照（glossary.db）不在此循環內重建
- **Q6 已決（C：兩層作用域）**：global 資產（跨書共享詞，per-language，glossary-llm-loop 專屬寫入）+ per-book lexicon 覆寫層；dict = **唯讀投影**；**per-book set 不回寫全域資產**（假同步，禁止）

## Constraints

- 不引進新 NLP 引擎、不訓練/微調模型（授權 + 成本）
- 治理合規：LLM 候選必須經人工（set）確認才可能進 source lexicon（SSOT #1）；prepare-nlp-set / prepare-nlp-review 永不寫 glossary.db（SSOT #2 只由 extractor/refine/resolve/seed 寫入）
- set/review 只處理原文側（詞性/斷詞），**不產出翻譯 target**；lexicon 不得以空 target 寫入 glossary.db
- source lexicon 存放於 `state/<book>/source-lexicon.tsv`（**nlp/ 之外**，防被重建清空）；freeze = 一輪版本凍結，可解凍
- HanLP dictionary = global 資產 ∪ per-book 凍結 lexicon 的**唯讀投影**（glossary-llm-loop C 通道）；**無 json patch 層**
- nlp/ch*.json 格式契約由 08-10-T01-r18-resume-nlp 定義（含 digest 驅動重標註）；舊 `aggregate` key 檔需遷移或視為缺失重跑
- 重建作用域 = 僅 `nlp/`（sidecar 可丟棄）；glossary.db / chapters / manifest 一律不動
- EOS sentence split 不綁首版命令層（交給 08-10-T04-nlp-sentence-split，可延後）

## Acceptance Criteria

- [ ] `prepare-nlp` 命令存在，支援 dict 注入全量重建 `nlp/`（含補跑語意依 r18-resume-nlp 契約）；glossary.db 只做錨點增量同步——**既有 extractor/人工 target 永不覆蓋、永不刪除**（冪等：重跑同 set → unchanged 合併 aliases）
- [ ] `prepare-nlp-review` 逐章讀 nlp.json，產出候選（名詞/人名/敬稱/動詞/形容詞），**不寫回 nlp json**，**不產出翻譯 target**；取證（reason/章節）存可丟棄 `nlp-review/`
- [ ] `prepare-nlp-set` 以 source-lexicon.tsv（TSV 3 欄）list/confirm/freeze；confirm 文案明定「只確認原文詞界，不確認譯法」
- [ ] 閉環：freeze → 重跑 `prepare-nlp` → 標註改善可量化（如「クリトリス」命中不再切散）；凍結 set 詞以錨點進 glossary.db，extractor 後續填充 target 不產生衝突
- [ ] 兩層作用域生效：global 資產 ∪ per-book 凍結 lexicon 投影 dict；per-book set 不回寫全域資產
- [ ] 翻譯流程 extractor / refine / seed 寫 glossary.db 行為不破壞（空 target 填充規則僅影響錨點條目）
- [ ] 循環可重入：重跑冪等、斷點續跑契約不破壞；source-lexicon.tsv 永不被命令刪除
- [ ] meta 連結：4 個 child tasks 掛接完成（含 nlp-config-params），依賴順序寫入 child artifacts；EOS 句界可延後
- [ ] 既有 6 個 08-10 任務的 prd 決策不被違背（尤其 r18-seed-glossary 的 SSOT 治理）

## Out of Scope

- POS 模型訓練/微調、更換 NLP 引擎
- LLM 直接 patch nlp json（已定案：不做）
- set/review 產出翻譯 target（已定案：target 走 extractor）
- 整合 translate 主流程（translate 維持不觸發 nlp）
- 敬稱治理（屬 08-10-honorific-keepstyle-fix）
- 全書翻譯審校（現行 review 命令）不改動

## Open Questions

- 無（Q1/Q2/Q3/Q4/Q5/Q6 全部已定案；殘餘設計細節見 design.md）
