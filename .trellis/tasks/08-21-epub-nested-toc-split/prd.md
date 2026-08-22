# EPUB 巢狀 TOC 切章：depth-0 單書名時下探

## Goal

修復合併版 EPUB（如 `_All.epub`）只解析成一章的問題。合併工具把兩卷包成
「書名 → 卷 → 章」三層 TOC，現行 `TopLevelTocStrategy` 只取 `depth == 0`
節點切章，而合併版 depth-0 恰只有「書名」一項 → 全書整章。

期望：合併版與其兩個來源分冊一樣，按實際章節切分。

## Requirements

- 當 TOC depth-0 層只有**單一**可定位邊界（典型為「書名/封面」包裝節點）時，
  `TopLevelTocStrategy` 自動下探到最深仍有可定位邊界的層級，以該層節點切章。
- **向後相容**：既有扁平書（depth-0 多節點）與兩層 PART/Section 書（depth-0
  多節點）行為不變；depth-0 有 ≥2 個可定位邊界時維持現行「最高層切章」。
- 切章策略名稱 `top-level-toc` 保持不變（`epub_split_strategy` meta 向後相容）。
- 下探僅發生在 depth-0 恰有 1 個可定位邊界時；不影響 unlinked span 分組繼承邏輯
  （`_logical_chapters` 既有的 inheritance 處理）。

## Acceptance Criteria

- [ ] 新增三層巢狀 TOC（書名→卷→章）樣本：`read_epub` 後 `doc.chapters`
      按**章**層切分（非 1 章、非僅卷層），章標題與 segment 正確。
- [ ] 既有扁平與兩層巢狀測試全綠（`test_nested_toc_splits_only_top_level_*`、
      `test_unlinked_top_level_nav_groups_*` 等不退化）。
- [ ] `TopLevelTocStrategy.select`：depth-0 單節點時下探，≥2 節點時保持原行為。
- [ ] 用真實 `_All.epub`（`全人類..._All.epub`）驗證：不再整章，能切出多個章節。
- [ ] `uv run ruff check .` 與 `uv run pytest tests/test_ingest.py` 全綠。

## Notes

- 核心切章邏輯，影響所有 epub 解析；必須回歸測試來源分冊不受影響。
- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
