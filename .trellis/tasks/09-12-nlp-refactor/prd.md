# Refactor nlp-* commands into nlp/ package

## Goal

把 `cli.py` 中殘留的 NLP 命令邏輯（`nlp-util` 渲染/掃描輔助 + 命令編排 + 錨點校驗 + occurrence 渲染）搬入 `trans_novel/nlp/` 包，使 `cli.py` 的 `nlp-*` 命令變為純 Typer wrapper。`nlp/` 包成為 NLP 命令邏輯的 SSOT。

## Requirements

- 建立 `trans_novel/nlp/util.py`，收攏 8 個 `_nlp_*` 渲染/掃描輔助（去下劃線前綴，包內公開名）。
- 把 `nlp-util` 命令編排（sidecar glob + reviewed 集合 + 命中掃描迴圈）搬入 `nlp/util.py`。
- 把 `_nlp_anchor_exists`、`_nlp_load_sidecar_seg`、`_print_occurrences` 搬入 `nlp/util.py`。
- `cli.py` 的 `nlp-util` 命令削為純 wrapper（委派 `nlp/util.nlp_util_scan`）；`nlp-grep` / `nlp-fix` 保留 Typer 參數校驗 + 交互 + 業務編排，僅將渲染/掃描/錨點 helper 歸 `nlp.util`（SSOT）。
- 更新 `nlp/__init__.py` 的 `__all__` 匯出新符號。
- `nlp/util.py` 導入 `Console` + `cell_len`（rich，專案既有依賴）。

## Constraints

- 行為保持：函數逐字搬遷，渲染輸出 byte-identical；不重命名、不加抽象（最小編輯原則）。
- 不碰 `nlp-grep` / `nlp-fix` 的既有委派邏輯（已薄）。
- 一次只派一個 agent，串行執行（調度硬約束）。
- 不為 prompt 新增單元測試（既有迴歸測試守衛）。

## Acceptance Criteria

- [ ] `trans_novel/nlp/util.py` 存在，含搬遷的 8 個輔助 + `nlp-util` 編排 + `_nlp_anchor_exists` + `_nlp_load_sidecar_seg` + `_print_occurrences`。
- [ ] `cli.py` 中 NLP 渲染/掃描/錨點 helper 全部歸 `nlp.util`（`grep -oE "_nlp_*|_print_occurrences" cli.py` = 0 匹配）；`nlp-util` 命令為純 wrapper，`nlp-grep` / `nlp-fix` 保留 Typer 校驗 + 交互編排。
- [ ] `nlp/__init__.py` 匯出新符號。
- [ ] NLP 回歸全綠：`uv run pytest tests/test_nlp.py tests/test_nlp_real.py tests/test_ner_csv.py tests/test_ner_blacklist.py tests/test_corrections.py tests/test_refine.py tests/test_translator_nlp.py tests/test_annotations.py tests/test_cli.py`。
- [ ] `uv run trans-novel nlp-util --help` 輸出與重構前一致（`nlp grep` / `nlp-fix` 命令名以 Typer 實際註冊為準）。
- [ ] ruff lint 乾淨（`uv run ruff check trans_novel/`）。

## Notes

- 本任務為複雜任務：需 `design.md` + `implement.md` + unlazy gates（`.unlazy/nlp-refactor/`）。
- 驗收標準皆為可觀測（驗證指令 + 預期輸出）。
