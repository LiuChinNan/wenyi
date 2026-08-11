# PRD — prepare-nlp review 命令：LLM 候選 → pending

## Goal

提供 `trans-novel prepare-nlp-review <book> [--chapter N]`：LLM（cheap tier）逐章讀原文 + `nlp/ch{N}.nlp.json`（tok/pos/ner），判斷分詞/實體錯誤，產出候選 `{source, type, reason}` 合併入 `source-lexicon.tsv` 標記 `pending`；取證（reason/章節/fingerprint）另存可丟棄 `nlp/review-<ts>/`。**不寫回 nlp json、不產翻譯 target、不寫 glossary.db**（source-side only）。

## Background（證據）

- 現行 review 有「全書翻譯完成」gate + shadow overlay（changes/patch）→ 本命令是**輕量版**：無 gate、無 overlay（meta design.md §2.2）。
- Q5 已決（A：候選直接進 set 檔）：review 候選**直接寫入 source-lexicon.tsv** 標記 `pending`，`prepare-nlp-set` 只做過濾確認（meta prd.md §Requirements d）。
- Oracle P2：TSV 保持三欄 SSOT——reason 不進 TSV；取證是 review 元資料，存可丟棄 `nlp/review-<ts>/`（meta design.md §2.2）。
- LLM 輸出契約：JSON schema `{candidates:[{source,type,reason}]}`；`_ask_json` parse 失敗回退預設值（Agent 契約，不讓單一 LLM 失敗中斷管線）。
- 典型候選：被切散的詞（「クリトリ|ス」→ クリトリス）、人名（NER 漏抓）、敬稱附著、動詞/形容詞複合形（meta design.md §2.2）。
- freeze 期間合併被拒（提示先解凍）——freeze 狀態由 T05 模組讀取。

## Requirements

1. CLI：`trans-novel prepare-nlp-review <book> [--chapter N]`（預設全章）
2. **輸入**：每章原文（`chapters/ch{N}.json` source segments）+ `nlp/ch{N}.nlp.json`（tok/pos/ner，T01 sidecar 契約）
3. **LLM 職責**（cheap tier，逐章）：判斷分詞/實體錯誤 → 候選 `{source, type, reason}`；`type` ∈ `noun|person|honorific|verb|adj`（原文 segmentation override 提示）
4. **SSOT 寫入**：候選合併入 `source-lexicon.tsv` 標記 `pending`（T05 模組去重 by `source+type`；**已 confirmed 跳過**；已 pending 更新 reason 不重複）
5. **取證另存（可丟棄）**：`nlp/review-<ts>/ch{N}.json` 保存候選 + reason + 章節 + sidecar fingerprint——reason 不進 TSV
6. **不寫回 nlp json**（無 patch 層）；**不產出翻譯 target**；**不寫 glossary.db**
7. freeze 狀態：凍結中 → 拒絕合併並提示先解凍
8. 並行寫入安全：多章候選合併 TSV 用原子寫 + lock（與 T07 共用協定）

## Acceptance Criteria

- [ ] 逐章產出候選並合併入 TSV 標 `pending`；`--chapter N` 只處理指定章
- [ ] 去重：同 (source,type) 不重複插入；已 confirmed 的 source 跳過
- [ ] **不寫回 nlp json**（驗證：nlp/ch*.nlp.json 內容/mtime 不變）；**不產翻譯 target**；**不寫 glossary.db**
- [ ] 取證檔 `nlp/review-<ts>/ch{N}.json` 含候選 + reason + 章節 + fingerprint；TSV 維持三欄（無 reason 欄）
- [ ] 凍結中執行 → 明確拒絕 + 提示先解凍
- [ ] `_ask_json` 失敗 → 回退預設值不中斷管線（fake LLM 測試）
- [ ] 新增測試（含 fake LLM / 契約 parse 失敗路徑）；全套件測試綠

## 依賴 / 關係

- **必等**：T05（lexicon TSV 模組：去重/原子寫/狀態）；T01（sidecar 契約，讀取 nlp json 的輸入格式）
- 實務輸入：T06 產出（或現行 `prepare --nlp` 產出）的 nlp json
- 與 T07 共用 TSV 並行寫入（lock 協定）
- 可延後：T04（EOS 句界）

## Out of Scope

- 直接 patch nlp json（已定案：不做）
- 產出翻譯 target / 寫 glossary.db（全域禁止）
- 全書翻譯審校（現行 review 命令，不改動）
- EOS 句界整合（→ T04）
