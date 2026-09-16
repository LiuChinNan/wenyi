# Design — 最小修 ruby-aware

## 根因（已驗證）
系統有兩份 source 表示：
- `chapters/*.json` `Segment.source` = **ruby-bearing**（`梅〘うめ〙屋…子〘こ〙`）——組版用。
- `nlp/ch*.nlp.json` `sentences`/`tok` = **ruby-stripped**（`梅屋敷`/`櫻子`）——NLP 用。

閉環在三處對 bearing source 直接匹配，ruby 詞必斷：
| 位置 | 現況 | ruby 詞結果 |
|---|---|---|
| `grep_term` (nlp/grep.py:79) | `source.find(term)` on bearing | -1 → 未找到 |
| `segment_surface_spans` (refine.py:593) | `source.find(surface)` on bearing | -1 → 無 span |
| `locate_surface_occurrence` (refine.py:727/721) | `join(tok)!=source` 守則 / `source.find` | None → 靜默跳過 |
| `collect_surface_variants` is_partial (refine.py:665) | `join(tok)!=source` | ruby 段恆判 partial |

## 契約
- 所有「找 surface」統一在 **ruby-stripped** 空間計序與定位。
- 渲染（apply-nlp `render_source_annotated`）需 **bearing** 座標 → 最終 offset 必須 map 回 bearing。
- ruby 標記 `〘…〙` 是 source 的子序列插入：bearing 長度 = clean 長度 + marker 長度。
  stripped offset `C` → bearing offset = 在 bearing 中數到第 C 個「非 marker 字元」的位置。

## 偏移對映 helper
新增（放 `trans_novel/nlp/refine.py`，就近；或 `epub_reader` 與 `strip_ruby_markers` 同處）：
```python
def ruby_clean_to_bearing(source: str, clean_off: int) -> int:
    """stripped 座標 clean_off → bearing 座標。mirror strip_ruby_markers 的 〘…〙 配對語意。"""
    clean = 0
    i, n = 0, len(source)
    while i < n:
        if source[i] == "〘":
            j = source.find("〙", i)
            if j != -1:
                i = j + 1
                continue
        if clean == clean_off:
            return i
        clean += 1
        i += 1
    return n
```
（lone `〘` 無 `〙` 視為普通字元，與 `strip_ruby_markers` 正則 `〘[^〙]*〙` 一致。）

## 各函式改動
1. **grep_term**：`source = strip_ruby_markers(source)` 後再 `find`。snippet 取 stripped。
   occurrence 序號基於 stripped（與 sidecar 同基 → grep↔fix 序號一致）。
2. **segment_surface_spans**：
   - `joined = "".join(tok)`（本就 stripped）。
   - `clean = strip_ruby_markers(source)`；`pos = clean.find(surface)`；座標保守契約比對改
     `clean[:end] == joined[:end]`；回傳 `offset` 為 stripped 座標。
   - `is_partial` 不再於此算（交由 caller）。
3. **locate_surface_occurrence**：
   - 保真守則：`"".join(tok) != strip_ruby_markers(source)` → None。
   - partial 分支：`strip_ruby_markers(source).find(surface)` → stripped pos → `ruby_clean_to_bearing` map。
   - full 分支：算得 stripped `abs_off` 後 `return ruby_clean_to_bearing(source, abs_off)`。
4. **collect_surface_variants**：`is_partial = "".join(tok) != strip_ruby_markers(source)`。

## 共用 SSOT
`strip_ruby_markers` 已存在於 `trans_novel/ingest/epub_reader.py`（正則 `〘[^〙]*〙`）。
grep.py / refine.py import 它。glossary/store 內 `_RUBY_MARK_RE` 為重複定義，本任務不動
（clean-target 再統一），但行為需與 `epub_reader` 一致（已確認同正則）。

## 風險 / 回滾
- 只改匹配與偏移 map，不改儲存 → 回滾 = 還原這幾個函式。
- 非 ruby 段：stripped==bearing，行為完全不變 → 既有測試不回歸。
- 唯一新風險：`ruby_clean_to_bearing` 邊界（clean_off==len）。用測試鎖定。
