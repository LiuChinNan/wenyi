# Design — 消費端過濾 orphan PROVISIONAL

## 問題

`_build_understanding`（orchestrator.py:1218）Phase 3 FINAL re-seed 只對
book_scope 內的 source 呼叫 `seed_glossary(final=True)` → `upsert_term`。
抽樣熱身（Phase 1, `_prepare_locked`:825）寫入、但逐章 cheap 分析未確認的
source，其 `status='provisional'` 條目永不 promote、也無刪除路徑。

翻譯期消費：`terms_in_text(text)` → `terms_in(all_terms(), text)`（store.py:566/
534）→ **`all_terms()` 不過濾 status**（store.py:528）。故 orphan provisional
仍被注入翻譯 prompt，等同「未確認草稿當有效譯名」。

## 設計取捨

候選方案：

| 方案 | 機制 | 取捨 |
|---|---|---|
| A. 消費端過濾 provisional | `terms_in` 跳過 `status='provisional'` | 最小、單點；無新增 status、無刪除；orphan 自動排除（FINAL 後剩餘 provisional = orphan） |
| B. FINAL 刪除 orphan | reduce 後刪不屬 book_scope 的 provisional | 資料損失；抽樣找到但 cheap 漏掉的真實實體被刪 |
| C. 新增 status（如 stale）+ 過濾 | 改 enum、改 schema 語意 | 改 §7.3 契約、blast radius 大 |

採 **A**：符合全域最小化修改原則，與 §7.1「抽樣輸出不再是最終書級 scope」
（草稿非權威）一致。orphan 保留在 `all_terms`/`glossary list` 供 review，
人工 `resolve` 可 promote 回 ok 再注入。

**不誤傷實證**：`GlossaryTerm.status` 預設 `"ok"`（store.py:50/78），
extractor（extractor.py:322）與 refiner（refiner.py:98）都走預設 ok——
過濾 provisional 不影響它們寫回的已確認術語。conflict 保留現譯注入為既有
設計，不變。

## 契約變更

- `terms_in(terms, text)`：跳過 `status == "provisional"` 的項。
- `terms_in_text(text)`：語意隨 `terms_in` 改變（經同一路徑）。
- `all_terms()`：**不變**（仍回傳全部，含 provisional，供 CLI review）。
- glossary.db schema / status 值域：**不變**。

## 邊界

- `book_understanding=False`：Phase 2/3 跳過（orchestrator.py:1225），抽樣
  provisional 保留但不再注入——與「bu 關閉 = 不要書級預掃 glossary」一致；
  extractor 翻譯期仍以 ok 續充。此為可接受的語意收斂，非回歸。
- orphan 仍可見於 `glossary list`；人工 `resolve` 可收斂。
