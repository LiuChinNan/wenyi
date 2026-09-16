# Implement — 最小修 ruby-aware

## 執行順序（每步可獨立驗證）
1. **helper**：在 `trans_novel/nlp/refine.py` 加 `ruby_clean_to_bearing(source, clean_off)`（設計 §偏移對映 helper）。
2. **import**：`nlp/grep.py` 與 `nlp/refine.py` 頂部 `from ..ingest.epub_reader import strip_ruby_markers`。
3. **grep_term**（`nlp/grep.py:71-79`）：迴圈內 `src = strip_ruby_markers(seg.source or "")`；其餘 `find`/`snippet` 用 `src`。
4. **segment_surface_spans**（`refine.py:586-614`）：
   - `clean = strip_ruby_markers(source)`；`pos = clean.find(surface)`（while 迴圈）。
   - 座標保守契約：`if clean[:end] != joined[:end]:` 跳過。
   - 回傳 `offset` 用 stripped `pos`。
5. **locate_surface_occurrence**（`refine.py:689-743`）：
   - 守則：`if "".join(tok) != strip_ruby_markers(source): return None`。
   - partial 分支：`clean=strip_ruby_markers(source)`；`pos=clean.find(surface,...)`；`return ruby_clean_to_bearing(source, pos)`（驗證 `clean[pos:pos+len]==surface`）。
   - full 分支：算 stripped `abs_off` 後 `return ruby_clean_to_bearing(source, abs_off)`（最終 `source[abs_off:...]` 驗證改對 `strip_ruby_markers(source)`）。
6. **collect_surface_variants**（`refine.py:665`）：`is_partial = "".join(tok) != strip_ruby_markers(source)`。

## 驗證命令
```bash
# 1) 單元（新增 tests/test_nlp_fix_ruby.py）
uv run pytest tests/test_nlp_fix_ruby.py -q
# 2) 回歸（這些用例 source 無 ruby，須全綠）
uv run pytest tests/test_nlp_fix_canonical.py tests/test_glossary_review_loop.py tests/test_nlp_util.py -q
# 3) lint
uv run ruff check trans_novel/nlp/grep.py trans_novel/nlp/refine.py tests/test_nlp_fix_ruby.py
```

## Review gate
- `trellis-check` 跑 spec/lint/type 一致；確認非 ruby 段行為不變（既有測試綠）。
- 真實書手測：`uv run trans_novel nlp-fix fix All.epub 梅屋敷櫻子 --type PERSON --female --canonical`
  應列出 1 occurrence；選號後 `apply-nlp` 寫入 `source_annotated` 含 `<X-NER ...>梅屋敷櫻子</X-NER>`。

## Rollback
還原 `grep.py` / `refine.py` 上述 4 函式 + 刪 `tests/test_nlp_fix_ruby.py`。不改儲存，無資料遷移。
