# Ticket T2: ledger csv reader + 聚合 + 签名改

> 依赖 T1。详见 `.trellis/tasks/08-18-csv-glossary-ner/tickets/T1-config-ner-scope.md`。

## 阻塞边
- 无（纯函数，独立于 config 字段；scope 字符串语义由 T1 定义但函数只接收字符串）。

## 改动点
- `trans_novel/nlp/ledger.py`：
  - 新增 `read_ner_candidates_csv(path) -> list[dict]`
  - 新增 `reviewed_surfaces_from_csv(rows, *, scope, chapter=None) -> set[str]`
  - 新增 `ner_entities_from_csv(rows, *, scope, chapter=None) -> dict`
  - `split_lexical_evidence(lexical_evidence, reviewed_surfaces: set[str])` 签名改
  - `aggregate_lexical_evidence(lexical_evidence_list, reviewed_surfaces: set[str])` 签名改
  - `reviewed_surfaces(manual_ner_entries)` 保留 + `DEPRECATED by csv SSOT`
- `trans_novel/nlp/__init__.py`：导出 3 新函数。

## 验收（TDD red→green）
- 见 `tests/test_ner_csv.py` 新测试 + `tests/test_corrections.py` 既有 split/aggregate 测试改传 set。
