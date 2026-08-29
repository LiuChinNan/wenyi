# Design — Glossary 括號污染源清洗

## 核心決策

### 1. 共享拆分函式放哪
`split_parenthetical_source(source, source_text)` 放 `glossary/store.py`，鄰近 `source_matches_text`
（同模組、同依賴、extract 與 cli 都能 import）。回傳 `tuple[str,str] | None`。

正則：`^\s*(.+?)\s*[（(]\s*(.+?)\s*[)）]\s*$`
- group1 = 內層原文標籤（新 source）
- group2 = 外層譯文標籤（新 target / note）
- 任一群組為空 → `None`
- **mapping source first**：`source_matches_text(inner, source_text)` 為假 → `None`（確認內層真命中源文才拆，否則視為合法括號術語不動）

### 2. A（提取前哨）落在 extract 迴圈
`extractor.extract` 現有閘序：`source=_text(...)` → `_is_structural_reject` → `source_matches_text(source, source_text)`。
在 `_text` 之後、兩閘之前插入拆分：命中則 `source=inner`，且 `target` 為空時 `target=outer`。
後續閘對 `inner` 重新校驗（inner 已確認命中，必過 `source_matches_text`）。若 outer 不過 `source_matches_text(target, target_text)` 閘，條目被丟（安全退化）。

### 3. C（審校側拆分）落在 apply 層，不在 reviewer
reviewer 輸出 `source` 須命中 `batch_sources`，無法改寫 source 字串 → 拆分只能在 apply 層做。
`_run_glossary_review` 新增 `source_text` 參數；`glossary_review` 命令用 `store.load_chapters()` 組 `source_text` 傳入。

apply 迴圈（verdict=keep 且 source 命中 R1）：
- `old = store.get_term(source)`
- 重建 term：`source=inner`，`target = old.target or outer`，其餘欄位（type/gender/aliases/note/reading/first_chapter/status="ok"/provenance/keep）原樣帶入。
- 若 `store.get_term(inner)` 已存在 → 直接 `delete_term(old)`（重複，丟棄污染條目）。
- 否則 `delete_term(old)` + `upsert_term(new)`。
- `split += 1`；record 標 `split_from=old.source`，並把 record 的 `source` 改為 `inner`。
- dry-run：`source_text` 仍傳入以計算拆分建議，但 apply 區塊不執行重鍵；record 仍標 `split_from` 供報告。

### 4. summary / report schema
`summary` 新增 `split` 欄；`records` 元素可含 `split_from`。`glossary_review` 命令輸出行在 `split>0` 時補「，已拆分 N」。

## 風險
- 重鍵涉及 glossary SSOT（source 為 PRIMARY KEY）：先 delete 再 upsert，且 upsert 對已存在 inner 改走 delete-old 分支，避免 `term_conflicts` 污染。
- `keep` 白名單標記：重建 term 時帶入 `old.keep`，不洗掉人工標記。
- 不動 reviewer prompt 與 translator/merge。

## 相容性
- R1 為純新增函式，無破壞。
- `_run_glossary_review` 新增 keyword-only `source_text` 參數（預設 `None` → 不拆分），既有呼叫（test）不改行為。
