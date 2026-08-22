# Implement — EPUB 巢狀 TOC 切章：depth-0 單書名時下探

## 執行清單

1. **改 `TopLevelTocStrategy.select`**（`trans_novel/ingest/epub_chapters.py:28-53`）
   - 抽出私有 helper：給定目標 depth，依現行 `by_position` 去重 +
     `segment_anchor` 優先規則篩選邊界（保留現行 `TopLevelTocStrategy.select`
     主體邏輯）。
   - `select` 內先算 depth-0 邊界；若數量 == 1，計算 `toc_entries` 中
     `boundary_position` 為 int 的最大 depth；若最大 depth > 0，改用該
     depth 層邊界（helper 重跑）。
   - 否則維持原 depth-0 結果。
   - 更新 `TopLevelTocStrategy` docstring（中文）說明下探行為。

2. **新增測試樣本**（`tests/sample_data.py`）
   - 新增 `write_merged_nested_toc_epub(path)`：生成「書名(depth-0)
     → 卷(depth-1) → 章(depth-2)」三層 NAV，mirror `_All.epub` 結構。

3. **新增 pytest**（`tests/test_ingest.py`，`TestEpubIngest`）
   - `test_single_top_level_title_descends_to_chapter_level`：
     `read_epub` 三層樣本後，`doc.chapters` 按章層切分（>1 章、非僅卷層），
     標題/segments 正確。
   - `test_top_level_strategy_keeps_multiple_top_level_boundaries`：
     兩層 PART/Section 樣本（既有 `write_nested_toc_epub`）維持原行為
     （`["PART I", "PART II"]`）——確認不誤觸下探。
   - 直接單測 `TopLevelTocStrategy.select`：depth-0 單節點下探、≥2 節點
     不觸發。

4. **真實 epub 驗證**（手動，`uv run python`）
   - `read_epub("..._All.epub", "ja", "zh")` → 列印 `len(doc.chapters)` 與
     各章標題，確認不再整章。
   - 來源分冊（119153717 / 119844961）→ 章數不退化。

## 驗證指令

```bash
uv run ruff check trans_novel/ingest/epub_chapters.py tests/test_ingest.py tests/sample_data.py
uv run pytest tests/test_ingest.py -k "nested or top_level or merged or descends" -q
uv run pytest tests/test_ingest.py -q          # 全量回歸
```

## 審查關卡

- 下探條件嚴格限制在 depth-0 == 1；任何額外放寬需回歸既有測試。
- 不引入新策略名、不改 `_logical_chapters` 主流程。

## 回滾點

- 單檔案改動（`epub_chapters.py`）+ 測試；`git checkout` 該檔即可回滾。
