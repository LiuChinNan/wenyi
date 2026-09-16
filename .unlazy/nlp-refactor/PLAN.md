# Plan: nlp-refactor

Scope: nlp-refactor
Depth: tree 10（串行，一次一個 agent）
Mode: orchestrated（串行 dispatch，依調度硬約束）

## Contract

- Interfaces: `nlp/util.py` 公開符號 = `pad_display`, `segment_search_text`, `tok_offsets`, `find_ranges`, `ranges_to_tok_indices`, `get_cached_translation`, `print_hit_segment`, `render_occurrence`, `nlp_util_scan`, `anchor_exists`, `load_sidecar_seg`, `print_occurrences`。
- Ownership: `trans_novel/nlp/util.py`（新增）、`trans_novel/cli.py`（削薄）、`trans_novel/nlp/__init__.py`（匯出）。
- Dependencies: 串行鏈 R1→R10，每輪依賴前輪。
- Host launch mode: 串行 fallback（一次一個 agent）。
- Wave policy: 單 wave，一次一個 agent（不並行寫同一檔案）。
- Toolchain: uv + pytest + ruff；工作目錄 = 倉庫根。
- Conventions: 最小編輯、行為保持（byte-identical 渲染）、不為 prompt 寫單元測試。
- Manual review: G4（CLI help）+ G6（type-check）為主上人工證據。

## Current contract inventory

Contract revision: 1.

| ID | Required outcome or constraint | Owner | Observing gate or manual review | Disposition | Revision |
|---|---|---|---|---|---|
| C1 | `nlp/util.py` 收攏 8 輔助 + 編排 + 錨點 + occurrence 渲染 | R1-R5 | G1 | ACTIVE | 1 |
| C2 | cli.py `nlp-*` 命令為純 wrapper，無 NLP 邏輯殘留 | R6 | G2 | ACTIVE | 1 |
| C3 | NLP 回歸全綠（12 測試檔） | R8 | G3 | ACTIVE | 1 |
| C4 | CLI help 參數契約不變 | R8 | G4（manual） | ACTIVE | 1 |
| C5 | ruff lint 乾淨 | R9 | G5 | ACTIVE | 1 |
| C6 | type-check 無新增錯誤 | R9 | G6（manual） | ACTIVE | 1 |
| C7 | 一次只派一個 agent（串行） | R1-R10 | 調度硬約束 | ACTIVE | 1 |

## Tree（串行深度 10）

- 1 nlp-refactor ............ GATES.md
  - 1.1 R1 建 nlp/util.py 搬 8 輔助
  - 1.2 R2 nlp-util 編排入包
  - 1.3 R3 搬 anchor_exists
  - 1.4 R4 搬 load_sidecar_seg
  - 1.5 R5 搬 print_occurrences
  - 1.6 R6 cli.py 削薄為純 wrapper
  - 1.7 R7 更新 nlp/__init__.py 匯出
  - 1.8 R8 NLP 回歸全綠
  - 1.9 R9 ruff + type-check
  - 1.10 R10 spec 更新 + commit

## Leaf dispatch table

| Leaf | Owns | Needs | Tier | Planned wave | State |
|---|---|---|---|---|---|
| 1.1 | trans_novel/nlp/util.py | - | judgment | 1 | READY |
| 1.2 | trans_novel/nlp/util.py, trans_novel/cli.py | 1.1 | judgment | 2 | WAITING |
| 1.3 | trans_novel/nlp/util.py, trans_novel/cli.py | 1.2 | mechanical | 3 | WAITING |
| 1.4 | trans_novel/nlp/util.py, trans_novel/cli.py | 1.3 | mechanical | 4 | WAITING |
| 1.5 | trans_novel/nlp/util.py, trans_novel/cli.py | 1.4 | mechanical | 5 | WAITING |
| 1.6 | trans_novel/cli.py | 1.5 | judgment | 6 | WAITING |
| 1.7 | trans_novel/nlp/__init__.py | 1.6 | mechanical | 7 | WAITING |
| 1.8 | (測試執行) | 1.7 | mechanical | 8 | WAITING |
| 1.9 | trans_novel/** | 1.8 | mechanical | 9 | WAITING |
| 1.10 | .trellis/spec/**, ./git_commit_msg | 1.9 | judgment | 10 | WAITING |

## Status log

串行 dispatch：每輪完成並 reconcile 後才派下一輪。事件 append 至 `.unlazy/nlp-refactor/status.log`。
