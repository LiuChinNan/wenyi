# F1 design

## 数据流
`fix-nlp --extra X` → `_fix_nlp_ner` 建 entry 时加 `"extra": X`（manual dict `ner`）+ CSV 行加 `extra`
→ `apply-nlp` `_apply_nlp_impl` 读 `entry["extra"]` 渲染。

## 改动点（file:line）
- `cli.py:1757` `fix_nlp`：加 `--extra` 选项（`str | None`，default `None`；
  None=不修改既有条目、``""``=明确清空）。
- `cli.py:1201` `_fix_nlp_ner`：签名加 `extra: str | None = None`；entry 构建
  （`cli.py:1348`）加 `"extra": extra if extra is not None else ""`；merge 路径
  （`cli.py:1316-1324`）当 `extra is not None` 时同步 `prior["extra"] = extra`；
  CSV 行（`cli.py:1328` / `cli.py:1363`）写最终 extra（merge 后值，非命令行 None）。
- `cli.py:322` `_write_ner_candidates_csv`：`fieldnames`（`cli.py:331`）加 `"extra"`
  （DictWriter 已用 `row.get(key, "")`，无需改写入循环）。
- `cli.py:1864` `_apply_nlp_impl`：渲染（`cli.py:1942-1945`）改
  `f'<X-NER type={refine.escape_ner_attr(label)}{attr_part}>{refine.escape_ner_text(surface)}</X-NER>'`，
  其中 `attr_part = f' attr={refine.escape_ner_attr(extra)}' if extra else ""`
  （`escape_ner_attr` 已含外層引号，**勿再加**）。
- 转义 helper：`nlp/refine.py` 的 `escape_ner_attr`（= `xml.sax.saxutils.quoteattr`，
  含外層引号）+ `escape_ner_text`（= `escape`，content），与 `render_source_annotated` 同模块。

## 兼容性
- manual dict entry 新增可选 `extra` key：`ledger._validate_manual_ner_item` 须容忍未知 key
  （实现时确认；若拒则放行 extra）。`ner_dict_tags_for_hanlp`（`ledger.py:266`）只取 `tokens/tags`
  → 自动忽略 extra，不污染 HanLP dict。
- CSV 覆盖写语义不变；`lexicon --side new` 用 `DictReader`（`cli.py:2200`）容忍新列。
- 旧 chapter.json `source_annotated`（`<TAG>` 格式）保留至重跑 `apply-nlp`，不强制迁移。

## 测试
- 更新 `test_cli.py:2393 / 2476 / 2707`、`test_ingest.py:1059` 旧 `<TAG>` 格式断言 → 新 `<X-NER>` 格式。
- 新增：
  - extra 写入 manual dict entry + CSV 列；
  - extra 含 `"` → `quoteattr` 转义，XML 不破；
  - 无 extra → 省略 `attr`（`<X-NER type="PERSON:MALE">波多江</X-NER>`）。
