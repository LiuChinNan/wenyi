# PRD — 最小修：grep_term / locate ruby-aware

## Why
`chapters/*.json` 的 `Segment.source` 保留振假名標記（`梅〘うめ〙屋…子〘こ〙`），而 NLP
sidecar（`ch*.nlp.json`）的 `sentences`/`tok` 已 ruby-stripped。人治術語閉環
`nlp-util --grep` ↔ `nlp-fix fix` ↔ `apply-nlp` 在三處直接對 **bearing source** 做
`find` / 座標比對，導致任何帶 ruby 的詞（如人名「梅屋敷櫻子」）在 grep 階段即「未找到」、
即使繞過 grep，apply 階段也因 `join(tok) != source` 與 `source.find(surface)` 失敗而靜默跳過。

實證（state 真書 ch11 seg32）：`nlp-fix fix ... 梅屋敷櫻子 --canonical` →
「在源文中未找到未审出现，occurrences=0」；側車 `tok` 為 `梅屋敷`/`櫻子`（已 stripped）。

## What（範圍）
讓「在 source 找 surface」的全部邏輯統一對 **ruby-stripped** 文字匹配，再把最終渲染偏移
map 回 **bearing** 座標（ruby 標記是 source 的子序列插入，偏移可映射）。**不改儲存格式**，
chapter-JSON `source` 仍留 ruby（組版用）。

1. `trans_novel/nlp/grep.py:grep_term` — 匹配前 `source = strip_ruby_markers(source)`；
   snippet 取 stripped 文字。occurrence 序號在 stripped 空間計（與 sidecar 一致）。
2. `trans_novel/nlp/refine.py:segment_surface_spans` — `source.find(surface)` 改對
   `strip_ruby_markers(source)`；座標保守契約比對改 `strip_ruby(source)[:end] == joined[:end]`；
   回傳 `offset` 為 stripped 座標。
3. `trans_novel/nlp/refine.py:locate_surface_occurrence` —
   - 保真守則 `join(tok) == source` 改 `join(tok) == strip_ruby_markers(source)`；
   - partial 分支（`surface_offset` 非 None）`source.find(surface)` 改對 stripped；
   - full 分支算得 stripped `abs_off` 後，**map 回 bearing offset** 再回傳（渲染需 bearing 座標）。
4. `trans_novel/nlp/refine.py:collect_surface_variants` `is_partial = join(tok) != source`
   改 `join(tok) != strip_ruby_markers(source)`（ruby 段不應被判為 partial 錯切）。
5. 共用 `strip_ruby_markers`（`trans_novel.ingest.epub_reader`，已存在）做 ruby 正規化；
   新增 stripped→bearing offset 對映 helper（放 refine.py 或 epub_reader，就近）。

## 不做（out of scope）
- 不改 chapter-JSON `source` 儲存格式（ruby 仍留原處）。
- 不把 ruby reading 抽成獨立欄位（那是 child `ruby-prepare-understand`）。
- 不重構 glossary/store 內重複的 `_RUBY_MARK_RE`（clean-target 階段再統一 SSOT）。
- 不動 assemble / html_renderer（最小修只改匹配，不動儲存）。

## Acceptance（可觀測）
1. 單元：新增 `tests/test_nlp_fix_ruby.py`
   - `grep_term("梅屋敷櫻子", run_dir)` 對 source=`彼女の名前は、梅〘うめ〙屋〘や〙敷〘しき〙櫻〘さくら〙子〘こ〙。…`
     回傳 1 occurrence，snippet 不含 `〘`。
   - `locate_surface_occurrence(tok=["梅屋敷","櫻子"], source=bearing, tokens=["梅屋敷","櫻子"],
     surface="梅屋敷櫻子", occurrence=1)` 回傳 bearing offset，使
     `render_source_annotated(source, [(off, off+len, "<X-NER>梅屋敷櫻子</X-NER>")])`
     產出 `<X-NER>` 包住 `梅屋敷櫻子` 而非任一 `〘…〙` 標記。
   - `collect_surface_variants` 對該段回傳非 partial 的 1 型態、1 occurrence。
2. 回歸：`uv run pytest tests/test_nlp_fix_canonical.py tests/test_glossary_review_loop.py tests/test_nlp_util.py -q` 全綠（這些用例 source 無 ruby，驗證不回歸）。
3. 真實：`uv run trans_novel nlp-fix fix All.epub 梅屋敷櫻子 --type PERSON --female --canonical`
   不再報「未找到」；選號後 `apply-nlp` 寫入的 `source_annotated` 含正確 `<X-NER>` 包住 `梅屋敷櫻子`。
