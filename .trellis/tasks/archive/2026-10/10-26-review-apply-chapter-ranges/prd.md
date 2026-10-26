# review-apply：`--chapters` 章範圍支援

## Goal

主上問：「`review-apply --chapter` 支不支援章範圍？不行的話新增參數。」
現況 `--chapter` 是單一整數（`cli.py:1593`），逐章套用要跑 N 次。新增
`--chapters` 吃章範圍語法，一次套多章，且**不動** `--chapter` 既有語義
（`translate` / `review` 的同名旗標也維持單章）。

## Requirements

- R1 新旗標（僅 `review-apply`）：`--chapters "2-5,7,9-11"`，0 起、範圍**含頭含尾**；
  亦接受單值 `3` 與混合 `2,4-6`；容忍前後空白；重複章去重、輸出排序。
- R2 互斥：`--chapter` 與 `--chapters` 同時給 → 錯誤（Exit 1、零寫入）。
  `--chapter` 行為完全不變（回歸保護）。
- R3 空值即錯誤：`--chapters ""` 或僅空白 → 錯誤（不得靜默當「全部章」）。
- R4 語法錯誤友善報錯：`5-2`（起 > 止）、`a-3`、`3-`、`-3`、負數 → 錯誤訊息
  指出原文與原因，Exit 1、零寫入。
- R5 過濾：合併後 changes 只留 `row["chapter"] in chapters`；未指定 → 全書（現行）。
- R6 覆蓋檢查改為**逐章彙總**：對每個請求章，至少要有一個選中源覆蓋
  （`scope_chapter in (None, ci)`）——未覆蓋章**一次全部列出**
  （`审校范围不含第 3、7 章`），零寫入。單章時訊息與現行等價。
- R7 `scope` 落盤相容擴充：`{"chapter": <int|None>, "chapters": [int,...]|None}`——
  單章 `--chapter 2` → `chapter=2, chapters=[2]`；`--chapters` 多章 →
  `chapter=None, chapters=[...]`；未指定 → `chapter=None, chapters=None`。
  既有讀 `scope.chapter` 的程式與舊 `result.json` 不受影響。
- R8 事件（`review_apply_started/finished`）與 `summary` 契約不變（scope dict
  原樣帶出）。
- R9 不動 `translate` / `review` 的 `--chapter`、不動 `parse_selection` 4-tuple。

## Out of Scope

- 把範圍語法推廣到 `translate` / `review` / `polish`。
- 範圍搭配 `--all` 的語義變化（`--all` 仍是「全 viable 合併」，範圍只過濾章）。

## Acceptance Criteria

- [ ] AC1：`--chapters "0,2-3"` → 只寫 ch0/ch2/ch3，其他章 byte 級不變。
- [ ] AC2：`--chapter 2` 行為與現行一致（既有測試全綠 + 新增回歸斷言）。
- [ ] AC3：`--chapter 2 --chapters 1-3` → 錯誤、Exit 1、零 apply 目錄。
- [ ] AC4：`--chapters "5-2"` / `"a-3"` / `""` → 錯誤訊息含原文與原因、零寫入。
- [ ] AC5：選中源皆為章級且不含請求章（如 `--review-id <ch2-only> --chapters 2-4`）
      → `ValueError` 一次列出全部未覆蓋章、零寫入。
- [ ] AC6：`result.json` 的 `scope` 同時含 `chapter` 與 `chapters`，三種情境值正確。
- [ ] AC7：`uv run pytest tests/ -q` 僅餘既有 `test_glimmer_zhtw_smoke` 環境失敗；ruff 綠。

## 證據（現況程式碼）

- `trans_novel/cli.py:1593` `chapter: int | None = typer.Option(None, "--chapter", min=0, ...)`
- `trans_novel/cli.py:~1736` `service.run(..., chapter=chapter, ...)`
- `trans_novel/pipeline/review_apply.py` `run(chapter=...)`：`_merge_results(chapter=)`
  過濾 + `:968` 單章覆蓋錯誤 + `:1079` `scope = {"chapter": chapter}`
