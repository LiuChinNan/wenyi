# implement.md — CSV 升 NER SSOT：餵 glossary db pipeline

> 执行顺序 = 依赖序。每步完成后跑该步验证；全部完成后跑全量验证。不 git commit（Phase 3.4 统一提交）。

## 步骤

### 1. config.py：`ner_scope` 字段
- `PipelineConfig`（config.py:136）新增 `ner_scope: str = "all"`（:165 `glossary_scope` 附近，同注释风格：`all=全书聚合；chapter=仅本章`）。
- 验证：`uv run pytest tests/test_config.py -q`（若有）或新增断言默认值 == "all"。

### 2. ledger.py：csv reader + 聚合函数 + 签名改
- 新增 `read_ner_candidates_csv(path) -> list[dict]`：7 栏解析，缺文件 → `[]`，畸形行跳过 + warn。
- 新增 `reviewed_surfaces_from_csv(rows, *, scope, chapter=None) -> set[str]`。
- 新增 `ner_entities_from_csv(rows, *, scope, chapter=None) -> dict`（entities_reviewed/noreview，surface 聚合，occurrence_count=行数，label=首见）。
- `split_lexical_evidence`（:557）/ `aggregate_lexical_evidence`（:591）：`manual_ner_entries: list[dict]` → `reviewed_surfaces: set[str]`。
- `reviewed_surfaces(manual_ner_entries)`（:540）保留 + `DEPRECATED by csv SSOT` 注释（apply-nlp/HanLP 仍用）。
- 验证：新增 `tests/test_ledger.py`（或既有测试文件）——reader 解析/缺文件/畸形、scope all/chapter 聚合、occurrence_count、label 首见、reviewed 拆分。`uv run pytest tests/ -k "ledger or csv or lexical" -q`。

### 3. orchestrator.py：`_load_lexical_evidence` 重写（:451-483）
- 保留 sidecar 校验；新增 csv 读取（`store.run_dir/ner_candidates.csv`，缺文件 → 空 rows，nouns 仍流）。
- entities = `ner_entities_from_csv(rows, scope=config.pipeline.ner_scope, chapter=ci)`。
- reviewed set = `reviewed_surfaces_from_csv(...)`；nouns = `split_lexical_evidence(lexical_evidence, reviewed_set)` 的 nouns 两键。
- chapter scope：surface ∈ 章节源文（chapter_obj 或 store.load_chapter）校验，不在 → 跳过 + `logger.warning`。
- 回传 4-key dict。
- 验证：新增 orchestrator 测试——csv 驱动 entities（all/chapter）、stale 跳过 + warning 捕获、缺 csv → entities 空 + nouns 仍流。`uv run pytest tests/test_orchestrator.py -q`。

### 4. cli.py：`_lexicon_impl` reviewed 源切换（:1446）
- `aggregate_lexical_evidence(lexical_list, manual["ner"])` → `aggregate_lexical_evidence(lexical_list, reviewed_surfaces_from_csv(read_ner_candidates_csv(csv_path), scope="all"))`。
- manual dict 读取保留（apply-nlp/HanLP 用）。
- 验证：既有 lexicon 测试保持绿。`uv run pytest tests/test_cli.py -k "lexicon" -q`。

### 5. 全量验证（review gate）
- `uv run ruff check trans_novel/ tests/`
- `uv run pytest -q`（预期：全绿；`test_nlp_real.py` 已知并发资源竞争项除外——单跑通过即可）
- 真书冒烟（可选，需 provider key）：一章 translate，确认 extractor `entities_reviewed` 输出 = csv reviewed=true 行。

### 6. spec 更新（Phase 3.3）
- `.trellis/spec/backend/flow-diagrams.md`：csv = reviewed SSOT 契约（`ner_scope` all/chapter、机制 B 直取、stale 校验、lexicon 机制 A 保显示、split/aggregate 签名改）。

## 回滚点

- 步 1 后：删 `ner_scope` 字段即可（默认值不破坏）。
- 步 2 后：恢复 split/aggregate 旧签名 + 删新函数（调用点尚未改，安全）。
- 步 3/4 后：恢复 orchestrator/cli 调用点（git diff 反向应用）。
- 全程无数据迁移、无 schema 变更。

## 验收命令

```bash
uv run ruff check trans_novel/ tests/
uv run pytest -q
```
预期：ruff 全绿；pytest 全绿（test_nlp_real.py 并发资源竞争已知项除外，单跑验证）。