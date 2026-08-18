# Ticket T1: config `ner_scope` 字段

- **类型**: config 新增字段
- **依赖**: 无（根）
- **验收**: `PipelineConfig.ner_scope == "all"` 默认；`"all"` / `"chapter"` 两值语义（plain str，不 Literal 校验，mirror `glossary_scope`）。
- **改动**: `trans_novel/config.py` `PipelineConfig`（:165 附近）加 `ner_scope: str = "all"`。
- **测试**: `tests/test_config.py` 断言默认值。

# Ticket T2: ledger csv reader + 聚合 + 签名改

- **类型**: 纯函数 + 签名变更
- **依赖**: T1（消费 `scope` 语义，但函数本身独立）
- **验收**:
  - `read_ner_candidates_csv(path)`：缺文件→`[]`；7 栏解析；`reviewed` 解析 bool；畸形行跳过。
  - `reviewed_surfaces_from_csv(rows, *, scope, chapter=None)`：reviewed=true 的 surface 集合；chapter scope 先按 chapter 过滤。
  - `ner_entities_from_csv(rows, *, scope, chapter=None)`：回 `{"entities_reviewed","entities_noreview"}`；surface 聚合 occurrence_count=行数；label=首见。
  - `split_lexical_evidence` / `aggregate_lexical_evidence` 签名 `manual_ner_entries: list[dict]` → `reviewed_surfaces: set[str]`。
  - `reviewed_surfaces(manual_ner_entries)` 保留 + `DEPRECATED by csv SSOT` 注释。
- **改动**: `trans_novel/nlp/ledger.py` 新增 3 函数、改 2 签名、加注释；`trans_novel/nlp/__init__.py` 导出新增函数。
- **测试**: `tests/test_ner_csv.py` 新文件（reader/聚合/scope）；`tests/test_corrections.py` 既有 split/aggregate 测试改传 set。

# Ticket T3: orchestrator `_load_lexical_evidence` 重写（csv 驱动）

- **类型**: 集成改写
- **依赖**: T2（调用 ledger 新函数）
- **验收**:
  - 缺 csv → entities 空 + nouns 仍从 lexical_evidence 流（退化不杀名词）。
  - csv 驱动 entities（all/chapter scope 输出差异）。
  - chapter scope：surface ∉ 章节源文 → 跳过该 surface + warning 捕获。
  - 回传 4-key dict（render_nlp_annotations 零改动）。
- **改动**: `trans_novel/pipeline/orchestrator.py` `_load_lexical_evidence`（:451-483）重写；加 `import logging`。
- **测试**: `tests/test_orchestrator.py` 新增 csv 驱动 + stale 跳过 + warning 捕获 + 缺 csv 退化。

# Ticket T4: cli `_lexicon_impl` reviewed 源切换

- **类型**: 调用点切换
- **依赖**: T2
- **验收**: `aggregate_lexical_evidence(lexical_list, reviewed_surfaces_from_csv(read_ner_candidates_csv(csv_path), scope="all"))`；显示字节不变（fix-nlp 同时写 csv 与 manual dict，reviewed=true 行 == manual surfaces）。
- **改动**: `trans_novel/cli.py` :1446。
- **测试**: 既有 `tests/test_cli.py` lexicon 测试保持绿。

# Ticket T5: 全量验证 + spec 更新

- **类型**: 验证 + 文档
- **依赖**: T1-T4
- **验收**: `uv run ruff check trans_novel/ tests/` 绿；`uv run pytest -q` 绿（test_nlp_real.py 并发竞争除外）。
- **改动**: `.trellis/spec/backend/flow-diagrams.md` 追加 csv = reviewed SSOT 契约段。
