# Design: Refactor nlp-* commands into nlp/ package

## 目標模型（geju 格局）

`cli.py` 的 `nlp-*` 命令變為純 Typer wrapper；`trans_novel/nlp/` 包成為 NLP 命令邏輯的 SSOT。

## 邊界與擁有權

- **新增** `trans_novel/nlp/util.py`：收攏 NLP 顯示/掃描邏輯。
- **修改** `trans_novel/cli.py`：`nlp-util` / `nlp-grep` / `nlp-fix` 命令削薄為 wrapper。
- **修改** `trans_novel/nlp/__init__.py`：`__all__` 匯出新符號。

## 資料流與契約

### 搬遷映射（cli.py → nlp/util.py）

| cli.py 來源 | nlp/util.py 目標 | 說明 |
|---|---|---|
| `_nlp_pad_display` | `pad_display` | EAW 感知 padding（`cell_len`） |
| `_nlp_segment_search_text` | `segment_search_text` | 段級檢索空間（sentences/tok join） |
| `_nlp_tok_offsets` | `tok_offsets` | tok 串接偏移表 |
| `_nlp_find_ranges` | `find_ranges` | pattern 重疊命中範圍 |
| `_nlp_ranges_to_tok_indices` | `ranges_to_tok_indices` | 命中範圍 → tok index 集合 |
| `_nlp_get_cached_translation` | `get_cached_translation` | 章檔譯文快取 |
| `_nlp_print_hit_segment` | `print_hit_segment` | 命中段對齊渲染 |
| `_nlp_render_occurrence` | `render_occurrence` | 單一 occurrence 塊渲染 |
| `nlp_util` 編排（sidecar glob + reviewed 集合 + 命中迴圈） | `nlp_util_scan(store, grep, pos, chapter, before, after, skip_reviewed)` | 命令編排入包 |
| `_nlp_anchor_exists` | `anchor_exists` | `--idx` 錨點校驗 |
| `_nlp_load_sidecar_seg` | `load_sidecar_seg` | sidecar segments 映射（按章快取） |
| `_print_occurrences` | `print_occurrences` | occurrence 位點列舉 |

### 依賴

- `nlp/util.py` 導入 `from rich.console import Console` + `from rich.cells import cell_len`（rich 為專案既有依賴）。
- `nlp/util.py` 接收 `store`（`RunStore` 實例）與 `cache` dict 參數；`RunStore` 由 `nlp/grep.py` 已導入（`from ..pipeline.runstore import RunStore`），無 import 環。
- reviewed 集合建於命令層（`ledger.load_manual_dicts`）→ 傳入 `nlp_util_scan`。

## 取捨

- **取**：`nlp/util.py` 單點收攏顯示/掃描邏輯，cli.py 零 NLP 邏輯，包函數可獨立 import 測試。
- **捨**：不把輔助散進 `nlp/grep.py` / `nlp/fix_io.py`（local detail trap）；不加抽象、不重命名既有公開符號（最小編輯）。
- **相容性**：`nlp-grep` / `nlp-fix` 既有委派不動；`nlp-util` 命令簽名（Typer 參數）不變，僅實作搬入包。

## 回滾形態

- 單向搬遷：`nlp/util.py` 新增，cli.py 削薄。回滾 = 還原 cli.py 的 NLP 邏輯 + 刪 `nlp/util.py` + 還原 `__init__.py`。無資料遷移、無 API 破壞。

## 風險與首個證明點（goudi）

- **首個證明點**：R1-R2（搬 8 個輔助 + `nlp_util` 編排入 `nlp/util.py`）後，跑 `test_nlp.py` + `test_nlp_real.py` 綠 + `nlp-util --help` 不變。
- **Stop rule**：若回歸測試因行為差異失敗 → 停下來 reconcile，不硬推；若 `nlp/util.py` 引入 import 環或 rich 缺失 → 回滾 R1-R2。
