# design.md — nlp-fix export/import

## 架構與邊界

- 新頂層 Typer 組 `nlp_fix_app`，掛載名 `nlp-fix`（`cli.py:3887-3890` 同模式；組名含連字符，函數名用底線，沿用 `speech_app` 前例）。
- 搬遷單元（只搬這三段，不重寫邏輯）：
  1. 同書回放：`cli.py:2758 _import_candidates` + `_parse_idx_list`（`cli.py:~2710-2737`）→ 新模組 `trans_novel/nlp/fix_io.py`（`import_pack(rows, run_dir, gstore)` + `parse_idx_list`），cli 層只留 console/Exit。
  2. 跨書 merge：`cli.py:2741 _CANDIDATE_FIELDNAMES` + `cli.py:2820 _merge_candidates_to_target` → 同上 `fix_io.py`，輸出 schema 保持 13 欄不變（已知債，不統）。
  3. 匯出：`export.export_candidates` 加 `filename="glossary_candidates.csv"` 參數（默認保持舊行為）；`nlp-fix export` 以 `filename="nlp_fix_pack.csv"` 調用。`_CANDIDATE_FIELDNAMES`、`export_candidates` 欄序不動。
- `glossary import` 改 shim：打印 deprecation 警告 → 委派 `fix_io` 同函數（默認路徑 `--from` 默認值保持 `glossary_candidates.csv`；`--to-candidate` 委派 `--candidate` 路徑）。零行為差異。

## 資料流與契約

```
nlp-fix export: analysis+db+manual_dict --export_candidates(filename=nlp_fix_pack.csv)--> pack（含 idx)
nlp-fix import: pack --validate(manual)--> upsert_term+set_keep --idx--> _write_selected_occurrences（重推導 variants）--> _apply_nlp_rerun
nlp-fix import --candidate: pack --drop(idx,grep_count)--> merge(term key) --> <target>/glossary_candidates.csv（13 欄）
```

- 同書回放冪等：`_write_selected_occurrences` 既有 `merge_ner_candidates_rows` + occurrence 合併語義不動（`review_loop.py:380-394`）。
- 跨書 merge key：NFKC+casefold `term`（`export._normalize_key`），導入行覆蓋/新 term 追加；不開 `GlossaryStore`。
- book 參數契約：源檔路徑經 `_runstore_for`（spec backend index §2），不存在 Exit 1。

## Trade-offs

- shim 而非直刪：`docs/`、tests、用戶腳本大量調 `glossary import`；shim 保留行為，刪除留後續 task。代價：兩命令並存一版。
- 不統 13/14 欄 schema：統了會動既有測試快照（`test_glossary_review_loop.py` 斷言欄位），風險 > 收益；記債。
- 不搬 `_write_selected_occurrences` 本體：它是 `fix_all` 共用核心，import 與 fix 共用才保證語義一致；只搬調用層。

## 相容與回滾

- 相容：舊命令、舊檔名、舊 CSV 欄序全保留；新檔 `nlp_fix_pack.csv` 為加法。
- 回滾點：`cli.py` 組掛載行、`glossary/export.py` 新參數默認值、`fix_io.py` 新檔（刪即回滾）。`glossary.db` schema 不動。
- 風險檔：`trans_novel/cli.py`（~3900 行，改動集中命令層）、`trans_novel/glossary/export.py:237`（加參數）、`tests/test_cli.py`（glossary import 調用處）、`docs/usage.md` + `docs/zh/usage.md`。
