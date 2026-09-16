# Gates: nlp-refactor

OWNS: trans_novel/nlp/util.py, trans_novel/cli.py, trans_novel/nlp/__init__.py

Scope: 把 cli.py 殘留的 NLP 命令邏輯（8 個渲染/掃描輔助 + nlp-util 編排 + 錨點校驗 + occurrence 渲染）搬入 `nlp/util.py`，使 cli.py 的 `nlp-*` 命令變純 wrapper。

- [ ] G1: `nlp/util.py` 存在且收攏全部 NLP 顯示/掃描符號（8 輔助 + nlp_util_scan + anchor_exists + load_sidecar_seg + print_occurrences）
  CHECK: uv run python -c "from trans_novel.nlp.util import pad_display, segment_search_text, tok_offsets, find_ranges, ranges_to_tok_indices, get_cached_translation, print_hit_segment, render_occurrence, nlp_util_scan, anchor_exists, load_sidecar_seg, print_occurrences; print('UTIL_OK')"
  EXPECT: UTIL_OK
  EVIDENCE: pending

- [ ] G2: cli.py 無 NLP 邏輯殘留（`_nlp_*` 輔助 + `_print_occurrences` 全搬走，命令為純 wrapper）
  CHECK: grep -oE "_nlp_pad_display|_nlp_segment_search_text|_nlp_tok_offsets|_nlp_find_ranges|_nlp_ranges_to_tok_indices|_nlp_get_cached_translation|_nlp_print_hit_segment|_nlp_render_occurrence|_nlp_anchor_exists|_nlp_load_sidecar_seg|_print_occurrences" trans_novel/cli.py | wc -l
  EXPECT: 0
  EVIDENCE: pending

- [ ] G3: NLP 回歸全綠（含新 `test_nlp_util.py`，13 個測試檔）
  CHECK: uv run pytest tests/test_nlp_util.py tests/test_nlp.py tests/test_nlp_real.py tests/test_nlp_fix_canonical.py tests/test_nlp_fix_io.py tests/test_nlp_surface.py tests/test_nlp_digest.py tests/test_ner_csv.py tests/test_ner_blacklist.py tests/test_corrections.py tests/test_refine.py tests/test_translator_nlp.py tests/test_annotations.py tests/test_cli.py
  EXPECT: passed
  EVIDENCE: pending

- [ ] G4: CLI help 輸出不變（nlp-util / nlp-grep / nlp-fix 參數契約保持）
  CHECK: uv run trans-novel nlp-util --help
  EXPECT: 含 --grep / --pos / --chapter / --before / --after / --skip-reviewed 選項
  EVIDENCE: pending

- [ ] G5: ruff lint 乾淨
  CHECK: uv run ruff check trans_novel/
  EXPECT: All checks passed
  EVIDENCE: pending

- [ ] G6: type-check 無新增錯誤（既有 test_glossary_review_loop.py 的 None 屬性報錯為既有噪音，非本任務引入）
  EVIDENCE: pending

<!--
Authoring notes:
- G1/G2/G3/G5 為可執行門（CHECK + EXPECT）。
- G4/G6 為手動門（EVIDENCE: pending，需人審證據）。
- G2 的 `grep -oE ... | wc -l` 回傳殘留計數；0 = 全搬走。
- 每輪（R1-R10）對應 G1（R1-R5）、G2（R6）、G3（R8）、G4（R8 附帶）、G5（R9）、G6（R9）。
-->
