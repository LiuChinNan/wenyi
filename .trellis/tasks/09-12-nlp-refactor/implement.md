# Implement: Refactor nlp-* commands into nlp/ package

> 執行計劃（10 輪，串行，一次一個 agent）。每輪為一個可獨立驗收的交付物。
> 依調度硬約束：一次只派一個 agent，串行執行。
> **TDD 迴路（red → green）**：每輪先寫/補 seam 單元測試（RED，失敗），再搬遷/實作（GREEN，通過）。
> **prompt 相關單元測試跳過**（本任務無 prompt 改動）；確定性邏輯（計數、切分、字串偏移、校驗）照常寫測試。

## 前置

- 任務：`.trellis/tasks/09-12-nlp-refactor`
- 源：`trans_novel/cli.py`（NLP 命令邏輯）、`trans_novel/nlp/`（既有包）
- 目標：`trans_novel/nlp/util.py`（新增）
- 新測試檔：`tests/test_nlp_util.py`（8 個輔助 + 編排 + 錨點 + occurrence 渲染的 seam 測試）
- 驗證網：`tests/test_nlp*.py` + 相關回歸測試

## 輪次清單（有序，每輪 TDD red→green）

> 每輪流程：**(RED) 先寫/補 `tests/test_nlp_util.py` 中對應函數的 seam 測試（失敗）→ (GREEN) 搬遷/實作使測試通過 → 確認無回歸。**

- [ ] **R1** — (RED) 在 `tests/test_nlp_util.py` 為 8 個輔助寫 seam 測試（`pad_display`/`segment_search_text`/`tok_offsets`/`find_ranges`/`ranges_to_tok_indices`/`get_cached_translation`/`print_hit_segment`/`render_occurrence`，獨立期望值，非 tautological）→ (GREEN) 建 `trans_novel/nlp/util.py` 搬入 8 個輔助（去下劃線前綴）+ 導入 `Console` + `cell_len`（rich）。
  - 驗收：`uv run pytest tests/test_nlp_util.py` 綠；`uv run python -c "from trans_novel.nlp.util import pad_display, segment_search_text, tok_offsets, find_ranges, ranges_to_tok_indices, get_cached_translation, print_hit_segment, render_occurrence"` 無錯。
- [ ] **R2** — (RED) 補 `nlp_util_scan` 測試（grep 命中 / pos 篩選 / skip_reviewed）→ (GREEN) 把 `nlp-util` 命令編排（sidecar glob + reviewed 集合 + 命中掃描迴圈）搬入 `nlp/util.py` 為 `nlp_util_scan(store, grep, pos, chapter, before, after, skip_reviewed)`；`cli.py` 的 `nlp_util` 變純 wrapper。
  - 驗收：`uv run pytest tests/test_nlp_util.py tests/test_nlp.py tests/test_nlp_real.py` 綠；`uv run trans-novel nlp-util --help` 不變。
- [ ] **R3** — (RED) 補 `anchor_exists` 測試（錨點存在/不存在/occ 越界）→ (GREEN) 搬 `_nlp_anchor_exists` → `nlp/util.py` 為 `anchor_exists`；`nlp_fix_fix`（cli.py:2571）改調 `util.anchor_exists`。
  - 驗收：`uv run pytest tests/test_nlp_util.py tests/test_nlp_fix_canonical.py` 綠。
- [ ] **R4** — (RED) 補 `load_sidecar_seg` 測試（sidecar 缺失回空 dict）→ (GREEN) 搬 `_nlp_load_sidecar_seg` → `nlp/util.py` 為 `load_sidecar_seg`；`_print_occurrences` 改調 `util.load_sidecar_seg`。
  - 驗收：import 無環；`uv run pytest tests/test_nlp_util.py` 綠。
- [ ] **R5** — (RED) 補 `print_occurrences` 測試（occurrence 位點列舉）→ (GREEN) 搬 `_print_occurrences` → `nlp/util.py` 為 `print_occurrences`；`nlp_grep`（cli.py:2371）與 `nlp_fix_fix`（cli.py:2597）改調 `util.print_occurrences`。
  - 驗收：`uv run pytest tests/test_nlp_util.py tests/test_nlp*.py` 綠。
- [ ] **R6** — 削 `cli.py` 的 `nlp-util` / `nlp-grep` / `nlp-fix` 為純 wrapper（委派 `nlp/` 包），確認 cli.py 無 NLP 邏輯殘留。
  - 驗收：`grep -oE "_nlp_pad_display|_nlp_segment_search_text|_nlp_tok_offsets|_nlp_find_ranges|_nlp_ranges_to_tok_indices|_nlp_get_cached_translation|_nlp_print_hit_segment|_nlp_render_occurrence|_nlp_anchor_exists|_nlp_load_sidecar_seg|_print_occurrences" trans_novel/cli.py | wc -l` = 0。
- [ ] **R7** — 更新 `nlp/__init__.py` 的 `__all__` 與 import，匯出 `nlp/util.py` 新符號。
  - 驗收：`uv run python -c "from trans_novel.nlp import util"` 無錯。
- [ ] **R8** — 跑 NLP 全量回歸（含新 `test_nlp_util.py`）。
  - 驗收：`uv run pytest tests/test_nlp_util.py tests/test_nlp.py tests/test_nlp_real.py tests/test_nlp_fix_canonical.py tests/test_nlp_fix_io.py tests/test_nlp_surface.py tests/test_nlp_digest.py tests/test_ner_csv.py tests/test_ner_blacklist.py tests/test_corrections.py tests/test_refine.py tests/test_translator_nlp.py tests/test_annotations.py tests/test_cli.py` 全綠。
- [ ] **R9** — ruff lint + type-check。
  - 驗收：`uv run ruff check trans_novel/ tests/test_nlp_util.py` 乾淨；專案 type-check 無新增錯誤（`test_glossary_review_loop.py` 既有 None 屬性報錯為噪音，非本任務引入）。
- [ ] **R10** — spec 更新（`.trellis/spec/backend/` 記錄 `nlp/util.py` 結構）+ 準備 commit（`./git_commit_msg`，one-shot 批准）。

## 回滾點

- 每輪可獨立回滾：還原 cli.py 邏輯 + 刪/改 `nlp/util.py` + 還原 `__init__.py`。無資料遷移。

## 審查門

- R8 後用 `code-review` skill（兩軸：Standards + Spec）審查 diff。
- 對抗性審查：確認無隱藏呼叫者、無 import 環、渲染 byte-identical。
