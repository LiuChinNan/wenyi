# Implement — 有序清單

1. **cli.py 重命名**：`@nlp_app.command("fix-all")` → `"fix"`（cli.py:2711）；docstring「nlp fix-all」→「nlp fix」（cli.py:2748, 2755 等）。
2. **cli.py 去 NER/TOK/POS 參數**：自 `nlp fix` 移除 `--to/--label/--tag/--tok/--pos`（cli.py:2711-2747 區）。
3. **cli.py 刪 fix_nlp**：刪 `fix_nlp`(1861-1920) + `_fix_nlp_impl`(1042-~1367) + `_fix_nlp_tok_pos`(1144) + `_fix_nlp_ner`(1194)；清理 `lexicon` docstring 提及 fix-nlp（cli.py:1905,1945）。
4. **cli.py grep docstring**：「nlp fix-all」→「nlp fix」（cli.py:2692）。
5. **review_loop.py label 派生**：`_write_selected_occurrences` 去 `label` 參數，內部 `label = f"{type}/{subtype}" if subtype else type`；`fix_all` 呼叫處移除 `label=` 傳遞。
6. **apply.py X-NER schema**：渲染串改新格式（type/subtype/gender/extra/alias-to，空省略，無 note/target）。
7. **spec §15**（glossary-guidelines.md:1814, 1837-1846, 1848-1851, 1853-1857, 1904）修正。
8. **usage docs**：`docs/usage.md` + `docs/zh/usage.md` 命令名/參數/X-NER 格式同步。
9. **測試**：`test_glossary_review_loop.py` 去 `--label` 用例改 `--type`；加 X-NER 新 schema 斷言；`test_cli.py` 確認 fix-all/fix_nlp 移除。

## Validation（同 design.md §7）

- `uv run trans-novel nlp fix <book> <term> --type PERSON --extra "full name" --alias-to <canon>` → manual_dict.ner 含 label=PERSON/extra/alias_to；source_annotated 含 `<X-NER type="PERSON" extra="full name" alias-to="<canon>">`。
- `nlp fix --idx 0/0/1 <term> --type PERSON` 單錨點。
- `python -c "import trans_novel.cli"` 無 fix_nlp / fix-all。
- `ruff check trans_novel` + `pytest tests/test_glossary_review_loop.py tests/test_cli.py`。

## Review gates

- 每步後 `ruff` 通過。
- 步驟 5-6 後跑 `test_glossary_review_loop.py` 確認閉環 + X-NER schema。
- 步驟 7-8 後 grep usage docs 確認無 `nlp fix-all` / 舊 `nlp fix` 殘留。

## Rollback points

- 任一步可 `git checkout -- <file>` 回退（無資料遷移）。
- 整批完成後統一 commit（Phase 3.4）。
