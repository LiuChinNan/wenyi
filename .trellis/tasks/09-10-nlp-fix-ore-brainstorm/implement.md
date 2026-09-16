# implement.md — nlp-fix --no-db 執行計劃

## Ordered checklist

- [ ] 1. pack schema：`_CANDIDATE_FIELDNAMES` 尾部加 `no_db`（`fix_io.py:35-50`）；`export_candidates` 對 manual sidecar 兩類輸出（`no_db_terms` idx 空、ner 有 idx）；舊 pack 缺欄視 normal。
- [ ] 2. 免 store validator：pack-style 子集（必填 source、control-char、key-length、pair target、type／gender、alias、`alias_to` 非 self）+ sidecar anchor validation；partial 只讀同名 no-DB claim。
- [ ] 3. `nlp fix --no-db`：跳過 store 建構／validate／upsert／set_keep／DB alias merge；metadata→`no_db_terms`／NER entry；`--idx`／selection／`--all` 寫 manual＋reviewed CSV＋rerender；`--no-grep` claim only；`--alias-to` 保留 canonical.json 半；`TERM` optional；`--all` 印 count＋cap 200。
- [ ] 4. default import backup：逐 row 判 `no_db=1`（normal 照舊；no-DB 存 claim／materialize／批末 rerender；無 idx 僅 claim）；DB-backed-wins collision；counts 回報；double-import 冪等。
- [ ] 5. counts 可觀測：fix／import 輸出 requested／applied／skipped／collision（含 renderer token-mismatch skip）；不宣稱全成功。
- [ ] 6. (A) 資料治理：All 書 retire `俺 → 波多江` row，波多江 aliases 去 `俺`；人工核實龍田川／波多江直接引語各一例留 review note。
- [ ] 7. 文件：`docs/usage.md`＋`docs/zh/usage.md` 補 `--no-db`／`no_db`／backup／collision 段落（加法）。

## Validation commands

```bash
uv run ruff check .
uv run pytest tests/test_nlp_fix_io.py tests/test_glossary_review_loop.py
```

- disposable state copy first proof：fix `--no-db`（claim／`--idx`／小 `--all`／canonical）、export、default import（含 normal＋no-DB＋collision）、double-import byte-stable、DB byte-identical（normal import 除外）。
- CLI help proof：`--no-db` 下 `TERM` optional、舊調用不破。

## Review gates

- 每步對 `design.md` contracts；計數語義（requested／applied／skipped／collision）全鏈一致。
- 不為 prompt 模板加單元測試；確定性邏輯（`parse_idx_list`、`no_db` 併入、cap 判斷）照常測。
- 最後一輪 2.2 全 scope：`get_context.py --mode packages` 列層，載入各 index Quality Check。

## Rollback points

- 每步獨立 commit 可 revert；no-DB sidecar 以 pack 匯出留存。
- Stop：invalid metadata／anchor／collision／超 cap → 跳過或停止，不猜測寫入。
