# Implement — `--chapters` 章範圍

## 設計要點（PRD-only 輕量任務，技術決策記在此）

1. **解析器**放 `trans_novel/pipeline/review_apply.py`（模組級純函式，零 IO）：
   ```python
   def parse_chapter_ranges(raw: str) -> frozenset[int]:
       """`2-5,7` → frozenset({2,3,4,5,7})；非法輸入 raise ValueError（訊息含原文）。"""
   ```
   - 切 `,`、strip、空片段忽略；`a-b` 起止皆須 ≥0 且 a ≤ b；
   - 純 `a` 視為 `a-a`；非數字／負號／`5-2`／`3-` → `ValueError`；
   - 全部為空（`""` / 只有逗號空白）→ `ValueError`（R3）。
2. **CLI**（`cli.py` `review_apply`）：
   ```python
   chapters: str | None = typer.Option(None, "--chapters",
       help="套用多個章（0 起，逗號/範圍，如 2-5,7）；與 --chapter 互斥")
   ```
   - 互斥檢查在 `_require_input_file` 之後、`build_client` 之前（早退、零成本）；
   - 解析失敗 → `console.print` 錯誤 + `typer.Exit(1)`（沿用現有錯誤風格）；
   - 傳 `service.run(..., chapter=chapter, chapters=<frozenset|None>)`。
3. **Service**（`review_apply.py` `run`）：
   - 簽名增 `chapters: frozenset[int] | None = None`；
   - 開頭正規化：`if chapter is not None and chapters is not None: raise ValueError`；
     `selected = chapters if chapters is not None else ({chapter} if chapter is not None else None)`；
   - `_merge_results(chapter=...)` 改收 `chapters: frozenset[int] | None`：
     過濾條件 `chapters is None or row["chapter"] in chapters`；**保留** `chapter`
     相容參數（內部轉 set）以免動到既有呼叫端／測試。
   - 覆蓋檢查（現 `:963-969`）：改成逐章彙總：
     ```python
     uncovered = [ci for ci in sorted(selected or ()) if all(
         c.scope_chapter not in (None, ci) for c in candidates)]
     if uncovered: raise ValueError(f"...审校范围不含第 {'、'.join(map(str, uncovered))} 章...")
     ```
     只在 `changes` 為空時觸發（沿用現有 fail-loud 時機）。
   - `scope`：`{"chapter": chapter, "chapters": sorted(selected) if selected else None}`。
4. **文件/文案**：`--chapter` 與 `--chapters` 的 help/docstring、成功文案不變（章清單
   本來就由 `applied[]` 推導）。

## 順序清單

1. `review_apply.py`：`parse_chapter_ranges` + 單元測試（純函式，先紅後綠）。
2. `review_apply.py`：`_merge_results(chapters=)` 過濾 + `run(chapters=)` 正規化與覆蓋檢查。
3. `cli.py`：`--chapters` 選項、互斥、解析錯誤、傳參。
4. 測試（`tests/test_review_apply.py`）：
   - `test_parse_chapter_ranges_*`（合法/非法/空）；
   - AC1 多章套用（3 章 fixture，其他章 byte 不變）；
   - AC3 互斥（CLI Exit 1、零目錄）；
   - AC4 三個非法輸入（CLI Exit 1）；
   - AC5 未覆蓋章一次列全部；
   - AC6 `scope` 三情境；
   - AC2 回歸：既有 `--chapter` 測試不動即綠。
5. `spec`：`.trellis/spec/backend/review-pipeline.md` §Scenario 的 CLI 簽名與
   「`--chapter` 過濾時機」兩處同步（加 `--chapters`）。

## 驗收

```bash
uv run pytest tests/test_review_apply.py -q
uv run pytest tests/ -q        # 只許既有 test_glimmer_zhtw_smoke 2 支環境失敗
uv run ruff check trans_novel/ tests/
```

真書 drill（parent）：`review-apply "<epub>" --review-id review-20261025-155503-220690 --salvage --chapters 2-5`
（先 `--chapters` 解析後再選號；其他章 byte 不變）。

## 回滾點

- 純新增參數 + 內部 set 過濾；`git revert` 單一 commit 即完全回退，無資料遷移。
