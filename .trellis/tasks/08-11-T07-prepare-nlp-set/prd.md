# PRD — prepare-nlp-set 命令（DEPRECATED，2026-08-12：不實作）

> 父任務：`08-11-prepare-nlp-loop`（meta）。
>
> **狀態：DEPRECATED（作廢，2026-08-12）**。
> v3 方向的「TSV source lexicon 人工確認（set/freeze）」命令在 v9 方向下
> **整個作廢、不實作**。v9 取代機制：
> - 修正由 **LLM 全自動**寫入 correction ledger（C5：fixer 全自動）；
> - 低 confidence 條目留 ledger 帶 key，`review-nlp --show-low` 列出轉主上
>   檢視（C6：COMMENT 機制，同 glossary conflicts → resolve）；
> - **無人工 set 流程**。人工介面只有「看 ZH 譯文 + review-nlp 範圍 refine」。
>
> 完整方向糾正軌跡見 `08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`
> §0.3（第三次糾正，主上親寫 6 步規格）。本檔保留 v3 原 PRD 全文（決策軌跡，
> 不刪），供理解「為什麼曾有 set 命令、為什麼作廢」。
>
> **若未來需要「人工強制覆寫某標注」**：直接編輯 ledger 條目（SSOT，T05 模組）——
> 把該條目 confidence 提到門檻上 → 重跑 `review-nlp` / `prepare-nlp` overlay 即套用。
> **注意（Oracle review 2026-08-12 修正）**：不可用 `review-nlp --confidence 1.0` 達此目的——
> 門檻規則是 `confidence ≥ threshold`，threshold 設 1.0 只會讓**更少**修正被套用，
> 且 `--confidence` 是 threshold 覆蓋、不是指定某條目。人工覆寫 = 編輯 ledger 本身。

## v3 原 PRD 全文（DEPRECATED 歷史，不刪）

### v3 Goal

提供 `trans-novel prepare-nlp-set <book> list|confirm|freeze|unfreeze [args]`：
人工確認/管理 `source-lexicon.tsv`（SSOT #1）的薄 CLI——`list` 檢視、
`confirm` 確認/移除、`freeze`/`unfreeze` 一輪版本凍結。**永不直接寫
glossary.db**（SSOT #2 治理：只由 extractor/refine/resolve/seed 寫入）。

### v3 Background（證據）

- Q3 已決（C：TSV 純文字檔 + 薄 CLI）：set 檔 = `state/<book>/source-lexicon.tsv`
  （nlp/ 之外，防被重建清空），每行 `詞<TAB>型別<TAB>狀態`；CLI 只做
  `list` / `confirm` / `freeze`（meta prd.md §Requirements d）。
- Oracle P1 修正：`type` 是**原文 segmentation override 提示**，非翻譯契約、
  非 NER 保證 → CLI 文案必須防禦誤解。
- Oracle 紅藍審查：所有輸出明定「confirm 只確認**原文詞界**；**不確認譯法**
  ——翻譯對照走 `glossary refine/resolve/seed`」（meta design.md §2.3）。
- Q5 已決（A）：review 候選直接進 TSV 標 `pending`，本命令只做過濾確認
  （保留/砍掉/改類別）轉 `confirmed`；freeze 只認 confirmed。
- Oracle kill-list：freeze 非永久不可修改 → `unfreeze` 解凍進下一輪。
- 資料層（TSV 讀寫/去重/freeze 標記）由 T05 提供，本命令只做薄 CLI 包裝。

### v3 Requirements

1. CLI 子命令（依 meta design.md §2.3）：`list [--status pending|confirmed|all]`、
   `confirm <source|--all> [--type T]`、`--remove <source>`、`freeze`、`unfreeze`
2. **永不直接寫 glossary.db**；`confirm` 只改 TSV 狀態欄
3. 文案防禦：「confirm 只確認原文詞界；不確認譯法——翻譯對照走 glossary
   refine/resolve/seed」
4. 原子寫 + 鎖：與 T08 並行寫入（多章候選合併）不衝突
5. freeze 語意：freeze 後全表視為 confirmed（T06 重標註消費）；freeze 期間
   T08 review 合併被拒（提示先解凍）

### v3 Acceptance Criteria

- `list` 正確顯示三欄 + status 過濾 + freeze 狀態
- `confirm` / `--remove` → TSV 正確更新（原子寫）
- `freeze` 寫 `.frozen`；`unfreeze` 解除；freeze 後全表視為 confirmed
- **確認操作後 glossary.db 零變動**（db 檔案內容/mtime 不變）
- 輸出文案含「只確認原文詞界，不確認譯法」（grep 驗證）
- 未知 source / 非法 type 參數 → 明確錯誤
- 與 T08 並行寫入測試：無資料損毀、無重複行（lock 生效）
- 新增 CLI 測試；全套件測試綠

### v3 依賴 / Out of Scope

- **必等**：T05（lexicon TSV 模組）；與 T08 並行（共用 TSV，lock 協定）；
  消費方 T06（freeze 後重標註）
- Out of Scope：glossary.db 寫入（全域禁止）、LLM 候選（→T08）、dict 組裝/
  重標註（→T06）、翻譯 target 產出（→ extractor/refine/resolve/seed）

---

## 作廢對照（v3 → v9，防止誤讀）

| 面向 | v3 set 命令（DEPRECATED） | v9 取代機制 |
|---|---|---|
| 誰確認修正 | 主上人工 confirm TSV | LLM 全自動 + confidence 門檻（C5）|
| 低 confidence 出口 | pending → 主上 confirm | 留 ledger 帶 key → `review-nlp --show-low`（C6）|
| 人工強制覆寫 | confirm/freeze | 編輯 ledger 條目（confidence 提到門檻上）→ overlay 重跑即套用；**非** `--confidence 1.0`（門檻規則 conf ≥ threshold，1.0 反而最難套用）|
| SSOT | source-lexicon.tsv | correction ledger（pos.json/ner.json）|
| 版本凍結 | freeze/unfreeze | ledger revision（每次寫入 +1）|
