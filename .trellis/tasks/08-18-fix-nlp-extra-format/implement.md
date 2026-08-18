# F1 implement

## 有序步骤
1. `cli.py:1730` 加 `--extra: str = typer.Option("", "--extra", help="NER 补充注解（自由文本，如 'full name' / 'family name;link to ...'）")`。
2. `_fix_nlp_impl`（`cli.py:1049`）把 `extra` 透传给 `_fix_nlp_ner`；
   `_fix_nlp_ner`（`cli.py:1198`）签名加 `extra: str`，并在 entry 构建（`cli.py:1317`）加 `"extra": extra`，
   CSV 行 dict（`cli.py:1337-1350`）加 `"extra": extra`。
3. `_write_ner_candidates_csv`（`cli.py:322`）：`fieldnames`（`cli.py:331`）追加 `"extra"`。
4. 新增转义 helper（建议 `nlp/refine.py`）：
   `def escape_ner_attr(s): return xml.sax.saxutils.quoteattr(s)`、
   `def escape_ner_text(s): return xml.sax.saxutils.escape(s)`。
5. `_apply_nlp_impl`（`cli.py:1901`）改渲染，引用上述 helper：
   ```python
   attr_part = f' attr="{escape_ner_attr(extra)}"' if extra else ""
   tagged = f"<X-NER type=\"{escape_ner_attr(label)}\"{attr_part}>{escape_ner_text(surface)}</X-NER>"
   ```
6. 确认 `ledger._validate_manual_ner_item` 容忍 `extra` key（必要时放行，勿改为拒绝）。
7. 更新旧格式测试断言（`test_cli.py` / `test_ingest.py`）；新增 extra / 转义测试。

## 验证命令
- `uv run ruff check .`
- `uv run pytest tests/test_cli.py tests/test_ingest.py tests/test_nlp_surface.py`
- 真书 smoke：
  `fix-nlp --idx 5/411/1 --to 波多江秀一 --tag PERSON:MALE --extra "full name" *ID119844961*`
  → `apply-nlp` → grep `source_annotated` 含
  `<X-NER type="PERSON:MALE" attr="full name">波多江秀一</X-NER>`。

## Review gate
- 确认 HanLP dict_tags 仍不含 extra（单测覆盖 `ner_dict_tags_for_hanlp`）。
- 确认 `lexicon --side new` 输出未被新列破坏。
