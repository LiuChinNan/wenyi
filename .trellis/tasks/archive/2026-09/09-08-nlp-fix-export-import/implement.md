# implement.md — nlp-fix export/import 執行計劃

## Checklist（順序執行）

- [ ] 1. `trans_novel/glossary/export.py`：`export_candidates` 加 `filename="glossary_candidates.csv"` kwonly 參數，寫檔路徑改用它；默認行為 byte-identical。
- [ ] 2. 新檔 `trans_novel/nlp/fix_io.py`：從 `cli.py` 搬 `_CANDIDATE_FIELDNAMES`、`_parse_idx_list`、`_import_candidates`（改名 `import_pack`，console 改拋 `ValueError`/回傳計數由 cli 打印？最小改：保留 console，註明 library 層例外）、`_merge_candidates_to_target`（改名 `merge_pack_to_candidates`）；`cli.py` 改為 import 轉調（薄 wrapper，防雙份邏輯）。
- [ ] 3. `cli.py`：新 `nlp_fix_app = typer.Typer(...)` + `export` 命令（調 `export_candidates(..., filename="nlp_fix_pack.csv")`）+ `import` 命令（`--from` 默認 `<run_dir>/nlp_fix_pack.csv`，`--candidate` 切 merge 路徑，target 固定 `<run_dir>/glossary_candidates.csv`）+ `app.add_typer(nlp_fix_app, name="nlp-fix", ...)`。
- [ ] 4. `glossary import` 改 shim：警告 + 委派 `fix_io`（默認 `--from` 保持 `glossary_candidates.csv`；`--to-candidate` 走 merge 路徑）。
- [ ] 5. 測試：既有 `tests/test_glossary_review_loop*.py`、`tests/test_cli.py` 全綠；新增測試只覆蓋確定性邏輯（`parse_idx_list`、merge 去重/NFKC、export 檔名分流），**不寫 prompt 模板單元測試**。
- [ ] 6. 文件：`docs/usage.md` + `docs/zh/usage.md` 補 `nlp-fix export/import` 段落（加法）。
- [ ] 7. 驗證：`uv run ruff check .` + `uv run pytest`（至少 `test_glossary_review_loop.py`、`test_glossary_review_loop_integration.py`、`test_cli.py -k "glossary or nlp"`）全綠；手動 `nlp-fix export → import` 同書往返 + `--candidate` 跨書合併各跑一次。

## Review gates

- implement 後必經 `trellis-check`（spec 合規 + lint + tests + 跨層一致性）。
- 最終 2.2 跑全 scope：`get_context.py --mode packages` 列包 + 各 spec index Quality Check。

## Rollback points

- `git status --porcelain` 快照；新檔 `fix_io.py` 刪即回滾大半；`export.py` 參數默認值改回即回滾；掛載行刪除即下線新組。
- 高風險：`cli.py` shim 改錯導致舊行為漂移 → 對照 `git diff trans_novel/cli.py` 逐命令驗 `CliRunner` 舊測試。
