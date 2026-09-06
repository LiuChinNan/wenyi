# glossary 注入返工：nlp-fix 全字段 export + rowid 序保留

## Goal

返工（主上 0906-1114）：首版 trim 全删元数据熵损实锤；新规则 nlp-fix 可写字段有值必 export，不分 type 门控；conflict 单标记；`terms_active` rowid 追加序保留。

## Requirements

- 行格式：`- source → target(type；读音:R；性别:G；子类型:S；备注:N；状态:冲突)[别名: a, b]`；`reading/gender/type_secondary/note` 有值必 export，**不分 type**；空值整段省略；label 全词中文，禁单字简写（Q5）。
- note 全量 export（Q1=A；实测 max 89 字）。
- 仅 `status=conflict` 标 `；状态:冲突`，ok 不标；`provenance/keep/first_chapter/updated_at` 永不进 prompt（Q2）；`extra/alias_to` 走 X-NER/canonical 侧通道，术语行不重复（Q3）。
- retired 零注入（沿用 `terms_active`，守住）。
- `terms_active()` 排序 `ORDER BY rowid`（已落地，保留）。
- DB schema 不动。

## Acceptance Criteria

- [ ] 真实词条行内可见：PERSON 性别 / FOREIGN_LANG 原語 / IDIOM kind（`research/real-state-evidence.md:87-106` 实例）。
- [ ] 无 per-type 门控；label 全词无简写；空值省略。
- [ ] retired 零出现；provenance/keep/first_chapter/updated_at 零进 prompt。
- [ ] ruff + `pytest tests/ -k glossary` 綠。

## Out of scope

- known_context / translator rich 去重（sibling 子任務）；target 語言規則（`09-06-term-target-lang`）；标题路径 scope 过滤（`09-06-title-glossary-scope`，line 1847 实锤另立）。

## Dependencies

- 無前置；為 parent 首批（Staged 前半），返工重做 2.1/2.2。
