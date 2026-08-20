# Implement — 消費端過濾 orphan PROVISIONAL

## 執行步驟

1. `trans_novel/glossary/store.py` `terms_in`（:534 staticmethod）：在回圈中
   跳過 `term.status == "provisional"` 的項（`ok`/`conflict` 維持注入）。
   更新 docstring 說明 provisional 為草稿不注入、ok/conflict 注入。
2. `tests/test_glossary.py` 新增測試：
   - provisional 術語不命中 `terms_in`/`terms_in_text`；
   - ok / conflict 術語仍命中；
   - `all_terms()` 仍回傳 provisional（供 CLI review）。
3. 驗證：`uv run ruff check .` + `uv run pytest tests/test_glossary.py` + 全量。

## 不做

- 不改 schema / 不新增 status / 不刪除列。
- 不改 `all_terms()`（CLI list 仍全顯）。
- 不改 extractor / refiner / resolver / `_build_understanding`。

## 驗收

- [ ] ruff 全綠
- [ ] pytest（新增 + 既有）全綠
- [ ] provisional 不注入、ok/conflict 注入、all_terms 保留 provisional
