# PRD — prepare-nlp set 命令：source-lexicon TSV 管理

## Goal

提供 `trans-novel prepare-nlp-set <book> list|confirm|freeze|unfreeze [args]`：人工確認/管理 `source-lexicon.tsv`（SSOT #1）的薄 CLI——`list` 檢視、`confirm` 確認/移除、`freeze`/`unfreeze` 一輪版本凍結。**永不直接寫 glossary.db**（SSOT #2 治理：只由 extractor/refine/resolve/seed 寫入）。

## Background（證據）

- Q3 已決（C：TSV 純文字檔 + 薄 CLI）：set 檔 = `state/<book>/source-lexicon.tsv`（nlp/ 之外，防被重建清空），每行 `詞<TAB>型別<TAB>狀態`；CLI 只做 `list` / `confirm` / `freeze`（meta prd.md §Requirements d）。
- Oracle P1 修正：`type` 是**原文 segmentation override 提示**，非翻譯契約、非 NER 保證 → CLI 文案必須防禦誤解。
- Oracle 紅藍審查：所有輸出明定「confirm 只確認**原文詞界**；**不確認譯法**——翻譯對照走 `glossary refine/resolve/seed`」（meta design.md §2.3）。
- Q5 已決（A）：review 候選直接進 TSV 標 `pending`，本命令只做過濾確認（保留/砍掉/改類別）轉 `confirmed`；freeze 只認 confirmed（meta prd.md §Requirements d）。
- Oracle kill-list：freeze 非永久不可修改 → `unfreeze` 解凍進下一輪（meta design.md §2.3）。
- 資料層（TSV 讀寫/去重/freeze 標記）由 T05 提供，本命令只做薄 CLI 包裝 + 文案。

## Requirements

1. CLI 子命令（依 meta design.md §2.3）：
   - `list [--status pending|confirmed|all]`：顯示 source-lexicon.tsv（含 freeze 狀態提示）
   - `confirm <source|--all> [--type T]`：pending → confirmed；`--remove <source>` 刪條目
   - `freeze`：寫 `source-lexicon.frozen`（一輪版本凍結）；`unfreeze` 解凍
2. **永不直接寫 glossary.db**；`confirm` 只改 TSV 狀態欄
3. 文案防禦：所有 confirm/freeze 輸出明定「confirm 只確認**原文詞界**；**不確認譯法**——翻譯對照走 `glossary refine/resolve/seed`」
4. 原子寫 + 鎖：與 T08 並行寫入（多章候選合併）不衝突（沿用 `.run.lock` 或檔案層 lock）
5. freeze 語意：freeze 後全表視為 confirmed（T06 重標註消費）；freeze 期間 T08 review 合併被拒（提示先解凍）——狀態讀取由 T05 模組提供

## Acceptance Criteria

- [ ] `list` 正確顯示三欄 + status 過濾 + freeze 狀態
- [ ] `confirm <source>` / `confirm --all --type T` → pending 轉 confirmed，TSV 正確更新（原子寫）
- [ ] `--remove` 刪除指定條目（source+type）
- [ ] `freeze` 寫 `.frozen`；`unfreeze` 解除；freeze 後 `list` 顯示全表視為 confirmed
- [ ] **確認操作後 glossary.db 零變動**（驗證：db 檔案內容/mtime 不變）
- [ ] 輸出文案含「只確認原文詞界，不確認譯法」（grep 驗證）
- [ ] 未知 source / 非法 type 參數 → 明確錯誤
- [ ] 與 T08 並行寫入測試：無資料損毀、無重複行（lock 生效）
- [ ] 新增 CLI 測試；全套件測試綠

## 依賴 / 關係

- **必等**：T05（lexicon TSV 模組：讀寫/去重/freeze 標記/原子寫）
- 無其他前置；與 T08 並行（共用 TSV，需 lock 協定）
- 消費方：T06（freeze 後重標註）——本命令 freeze 產物是 T06 錨點同步的輸入

## Out of Scope

- glossary.db 寫入（全域禁止）；`glossary-set` 命令（Oracle 已砍）
- LLM 候選（→ T08）
- dict 組裝 / 重標註（→ T06）
- 翻譯 target 產出（→ extractor/refine/resolve/seed 既有通道）
