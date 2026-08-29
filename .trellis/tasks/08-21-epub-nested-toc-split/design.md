# Design — EPUB 巢狀 TOC 切章：depth-0 單書名時下探

## 問題

`TopLevelTocStrategy.select`（`trans_novel/ingest/epub_chapters.py:28-53`）只保留
`depth == 0` 且可定位的節點作為章邊界。合併版 `_All.epub` 的 NAV 是
「書名(depth-0) → 卷(depth-1) → 章(depth-2)」三層，depth-0 只有書名一項 →
策略選出 1 個邊界 → 全書整章（`epub_reader.py:911-951`）。

## 決策

**下探（descend）策略**：當 depth-0 層恰好只有 **1 個**可定位邊界時，視該節點為
「書名/封面」包裝節點，下探到**最深仍有可定位邊界的層級**，以該層節點切章。

理由：
- 真實案例（`_All.epub`）depth-0=1（書名）、depth-1=2（上/下卷）、depth-2=17（章）。
  下探到最深層 = 章層，得到與來源分冊一致的多章結果。
- 扁平書（來源分冊）depth-0 多節點 → 不觸發下探，行為不變。
- 兩層 PART/Section 書 depth-0 ≥2 → 不觸發，維持最高層切章。

### 觸發條件（保守）

僅當 **depth-0 可定位邊界數 == 1** 時下探。這避免誤傷正常書：
- depth-0 為 0（無可定位邊界）→ 維持 `spine-fallback` 或空，不介入。
- depth-0 ≥2 → 維持現行最高層切章。

### 下探目標層級

取 `toc_entries` 中 `boundary_position` 為 int 的最大 `depth`。若該最大 depth > 0，
則以該 depth 篩選邊界。若最深層仍只有 1 個（極端情況），結果退化為單章，可接受。

### 保留既有去重/錨點優先邏輯

下探目標層的邊界選取沿用現行 `by_position` 去重 + `segment_anchor` 優先規則，
不引入新邏輯。抽一個私有 helper 供 depth-0 與下探層共用。

## 邊界與相容性

- 策略名稱 `top-level-toc` 不變，`meta.epub_split_strategy` 向後相容。
- `_logical_chapters` 的 unlinked span 分組繼承邏輯（`epub_reader.py:822-855`）
  不受影響：那是針對無 href 的深度-0 分組節點，在 `select` 前已處理。
- 只改 `epub_chapters.py` 一個檔案；`epub_reader.py` 不需改動。

## 不做

- 不改 `_logical_chapters` 的主流程。
- 不新增第二個策略名稱 / 不改 spine-fallback 行為。
- 不重寫合併版 epub 檔案本身（那是資料層，非本 task 範圍）。

## 驗收

見 `prd.md` Acceptance Criteria。以真實 `_All.epub` + 既有/新增 pytest 驗證。
