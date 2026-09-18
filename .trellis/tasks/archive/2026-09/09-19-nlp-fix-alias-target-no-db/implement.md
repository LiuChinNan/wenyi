# Implement：執行清單

> Prompt 不寫單元測試（調度硬約束）：只靠既有迴歸測試守衛；確定性邏輯（只補空、self 排除）由既有測試覆蓋，不新增測試檔。

## 步驟

- [ ] 1. `character_identity.py`：`upsert_character_master` 已存在記錄分支改只補空（`_has_value(master[k])` 則跳過），`manual` 旗標語意不變；`normalize_character_aliases` 不動。
- [ ] 2. `review_loop.py`：`merge_absorb` 加 `a != canonical_source`。
- [ ] 3. `cli.py --no-db`：`alias_to`/`canonical` 分支跳過 `set_canonical_mapping`（`canonical_updated=False`），NER + rerender 照常；`--help` 補「--no-db 下不寫身份合併」一句。
- [ ] 4. 回歸驗證：
  - `uv run pytest tests/test_character_identity.py tests/test_nlp_fix_canonical.py tests/test_cli.py -q`
  - `uv run ruff check trans_novel/pipeline/character_identity.py trans_novel/glossary/review_loop.py trans_novel/cli.py`
- [ ] 5. 手動驗收（prd 三條）：另建測書或用 tmp state 跑 `nlp-fix fix --alias-to` / `--alias-to --no-db`，比對 `analysis.json` / `glossary.db` / `canonical.json` diff。

## 回滾點

- 每步獨立可 revert；`git diff` 限三檔內。
- 不動 `state/` 真實書籍；驗收用臨時複本。
