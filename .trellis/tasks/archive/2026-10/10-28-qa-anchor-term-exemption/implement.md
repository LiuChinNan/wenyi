# implement.md：QA 軟條目豁免（量測先行）

Parent：`.trellis/tasks/10-28-glossary-batch2`

## Gate 0 — 量測（必交付，零 LLM）

**禁止**在 `state/` 下寫任何檔案。量測腳本一律：

- 術語池：`GlossaryStore.load_terms_readonly(db_path)`（`store.py:628`，唯讀，不開寫連線）。
- 章摘要：`RunStore(run_dir, create=False)`（`runstore.py:54`，不建目錄）＋ `ConsistencyChecker._chapter_blocks(store)`。
- 估算：既有 `estimate_prompt_tokens`；不得呼叫任何 LLM（`ConsistencyChecker` 需要 client，用既有測試 fake 或最小 stub 滿足建構即可）。

量測項目（每本書一份）：

1. `all_terms` 池：總數、rigid 數（`binding_of(t.type)=="rigid"`）、anchor 數與百分比。
2. 實際注入池：沿用 `check()` 的 `_split_chunks` + `render_chunk` 路徑，逐 chunk 以 `GlossaryStore.terms_in(terms, chunk_text)` 求子集；統計 rigid/anchor 與整池聯集大小。
3. token 估算：`estimate_prompt_tokens(system, user)` 的「現行整池」vs「只留 rigid」差值與節省百分比。
4. 既有 issues 分類：對 `qa/qa-*/result.json` 的每條 `terminology` issue，判定其涉及 source 是否在庫、若在庫其 `type` 的 binding；輸出「rigid 命中／anchor 命中／非 glossary 來源」三類計數。

產出 `research/qa-pool-measurement.md`：每本書數據表 ＋ 可重跑命令 ＋ 分類表。

**已知樣本**（先行參考，需在報告中複核）：`state/全裸が合法のセックス大国に来たのに_日本人のオタ入ってるむちむち眼鏡の女の子とだけセックスしまくる話/qa/qa-20261025-210956-344718/result.json`（39 章、8 issues、池 399 條＝rigid 80／anchor 319）。

## Gate 1 — 決策

依 PRD D2 判準：anchor 佔注入池 < 50% 或估算節省 < 10% → 建議 kill；節省 ≥ 20% 且 anchor 命中率低 → 建議 go；其餘列數據請主上裁決。

把結論寫入 PRD「決策記錄」與 `task.json` meta（`decision=go|kill`）。

**kill 路徑到此結束**：`git status --porcelain -- trans_novel tests` 必須為空，直接進 archive。

## Gate 2 — 實作（僅 go 時）

1. `consistency.py:151` `terms = glossary.all_terms()` → 收斂為 rigid 子集（`binding_of`）。
2. `:166` `render_chunk` 的 `terms_in` 來源改為同一 rigid 池。
3. `:239` legacy `_check_single` 的 `glossary.terms_active()` 同批對齊。
4. `review_workflow.py`：把規則標識併入 QA 快取鍵——`_review_glossary_fingerprint` 只雜湊 DB 內容（`:287`），程式碼規則變更不會失效；將 `consistency-term-pool:rigid-v1` 併入 `checker.system_digest()` 的輸入，確保規則變更觸發重跑。
5. 測試：subset 只含 rigid；規則標識變更 → 快取不重用（不落 `consistency_qa_skipped`）。

驗證：`uv run pytest tests/test_consistency_budget.py tests/test_consistency*.py -q`（以實際檔名為準，先 glob），再 `uv run pytest -q` 與 `uv run ruff check trans_novel tests`。

## 回滾點

Gate 0/1 純唯讀，無回滾需求。Gate 2 改動限於 `consistency.py` + `review_workflow.py` 的快取鍵，revert 兩檔即可；DB 不動。

## 風險

| 風險 | 緩解 |
|---|---|
| 豁免後漏掉真不一致（軟條目真的漂移） | Gate 1 前先有 issues 分類數據；現有樣本 anchor 命中 0/6 支持低風險 |
| 快取重用過期 QA | Gate 2 步驟 4 的規則標識 |
| 量測腳本誤寫 `state/` | 唯讀 API（`load_terms_readonly`、`RunStore(create=False)`）＋ 收尾 `git status` 檢查 |
