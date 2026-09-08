# nlp-fix export/import commands

## Goal

同書 nlp-fix 記錄可匯出、可回放（跨 session / prompt 更新後）；跨書只帶 term 斷言進對方候選池，不帶 occurrence。`glossary export` 只保留候選生成，不動。

## Background（confirmed facts，皆有出處）

- `glossary export` = 候選生成器：`trans_novel/glossary/export.py:237 export_candidates`，讀 `character/term/canonical.json` + `glossary.db` SSOT + `nlp_dict.manual.json` idx，寫 `glossary_candidates.csv`（14 欄 + `idx` + `grep_count`，按 `grep_count` 降序）。
- `glossary import` 同書模式 = 混合體：`trans_novel/cli.py:2758 _import_candidates`（`validate_term_claim(manual)` + `upsert_term` + `set_keep` + `idx` 非空經 `_write_selected_occurrences` 重套 NER + `_apply_nlp_rerun`，單行非法跳過續跑）。
- `glossary import --to-candidate` = 純 term merge：`trans_novel/cli.py:2820 _merge_candidates_to_target`，按 NFKC+casefold 歸一 `term` 合併進目標書 `glossary_candidates.csv`（13 欄寫回，無 `grep_count`），不開 Store、不碰 db/annotation。
- `nlp fix` 一次寫三處（`trans_novel/glossary/review_loop.py:47-157,215-394`）：① term 斷言（`glossary.db` + `keep=1` + canonical 三閘）② occurrence 錨定（`manual_dict.ner` + `ner_candidates.csv reviewed=true`，`tokens`/`(ch,seg,occ)` 綁定本書切分）③ 衍生 `source_annotated`（重跑即得，不搬）。
- 域鐵律（`.trellis/spec/backend/glossary-guidelines.md` §15）：glossary=term 級、nlp=occurrence 級。同書 import 的 idx 重套是唯一跨域點，正是本次搬家理由。
- CLI 現狀：`trans_novel/cli.py:122 nlp_app`（`grep`/`fix`）、`cli.py:112 glossary_app`、`cli.py:3887-3890` 掛載 `glossary`/`canonical`/`nlp`/`speech`，無 `nlp-fix` 組。

## Requirements

1. 新增頂層組 `nlp-fix`（`trans-novel nlp-fix ...`），兩命令：
   - `nlp-fix export <book>`：匯出同書 fix 包 `nlp_fix_pack.csv`（**帶 `idx` occurrence**，與 `export_candidates` 同 14 欄 schema），供同書跨 session / prompt 更新後回放。
   - `nlp-fix import <book> [--from <csv>]`：同書回放 = upsert db + 按 `idx` 重套 NER（搬 `_import_candidates` 邏輯；重跑經 `collect_surface_variants` 重推導，不盲寫舊 tokens；單行非法跳過 + 警告，整批續跑）。
   - `nlp-fix import <book> --candidate [--from <csv>]`：跨書模式 = **丟棄 occurrence（忽略 `idx`/`grep_count`）**，只把 term 斷言合併進目標書 `glossary_candidates.csv`（搬 `_merge_candidates_to_target` 邏輯；不開 Store、不碰 db/annotation/manual_dict）。
2. `book` 參數沿用源檔路徑契約（`_runstore_for`，不存在 → Exit 1）。
3. 舊 `glossary import` 改為 deprecated shim：警告後委派給對應 `nlp-fix import` 路徑（同書默認 / `--to-candidate` → `--candidate` 語義），行為不變。本 task 不刪除舊命令。
4. `glossary export` 行為零變更。
5. 匯出檔名互不覆蓋：`nlp_fix_pack.csv` vs `glossary_candidates.csv`。`nlp-fix import --from` 默認 `<run_dir>/nlp_fix_pack.csv`；`glossary import` shim 默認路徑保持 `glossary_candidates.csv` 不變。

## Acceptance Criteria

- [ ] `trans-novel nlp-fix export <book>` 產 `nlp_fix_pack.csv`，含 term 全欄 + 非空 `idx`（ fix 過的 term），同書 `nlp-fix import` 回放後 `glossary.db` + `manual_dict.ner` + `ner_candidates.csv` 與匯出前一致（reentrant，冪等 double-import 不變）。
- [ ] `nlp-fix import --candidate` 把來源包 term 斷言合併進目標書 `glossary_candidates.csv`，目標書 db/`manual_dict`/`source_annotated` 零變更，且合併後 CSV 無來源書 `idx` 殘留語義問題（`idx` 欄按現有 13 欄寫回契約處理，不引入跨書錨點）。
- [ ] 舊 `glossary import`（兩模式）經 shim 行為不變，既有測試全綠（允許測試改調新命令，但舊命令測試保留至少一條 shim 回歸）。
- [ ] `uv run ruff check .` 全綠；`uv run pytest` 全綠。
- [ ] `docs/usage.md` + `docs/zh/usage.md` 的 `glossary import/export` 章節補 `nlp-fix` 說明（只加段落，不重寫既有語義）。

## Out of Scope

- 跨書 occurrence 自動重接地（新書全文重掃建錨點）——留後續 task，本次 `--candidate` 只做 term merge。
- `glossary import` 刪除；13 欄 vs 14 欄寫回 schema 統一（已知債，不在本 task 修）。
- prompt 模板專用單元測試（依調度約束，prompt 只靠既有迴歸測試守衛）。

## Open Questions

- 無（全為已決；shim 而非刪除若主上要直刪，review 時一句話推翻）。
