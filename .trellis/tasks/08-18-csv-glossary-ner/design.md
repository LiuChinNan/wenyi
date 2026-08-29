# design.md — CSV 升 NER SSOT：餵 glossary db pipeline

## 背景与决策

- 机制 B（研究结论）：csv 直接当实体源，不经 lexical_evidence 候选池（机制 A 有 staleness trap：analyzer 重跑 → lexical_evidence 变 → csv surface 失配 → reviewed 实体静默丢失）。
- scope 选项（主上裁示）：`pipeline.ner_scope` = `all`（默认，全书聚合）/ `chapter`（仅本章），mirror `glossary_scope` 模式（config.py:165）。
- NER 注入保持 user prompt（`$nlp_annotations`）；system prompt 不动。
- manual dict 保留（apply-nlp/HanLP 用）；csv 只接管 glossary 管线 reviewed 源。

## 数据流（改后）

```
ner_candidates.csv（7 欄）──read_ner_candidates_csv──▶ rows
                                                        │
              ┌─────────────────────────────────────────┤
              │ ner_entities_from_csv(rows, scope, chapter)   （机制 B：直接实体源）
              │   ├─ entities_reviewed = rows[reviewed=true]  聚合 {surface,label,occurrence_count}
              │   └─ entities_noreview = rows[reviewed=false] 聚合（lexicon 显示用）
              │
              │ lexical_evidence（nlp.json）──split_lexical_evidence(le, reviewed_surfaces_from_csv(...))
              │   └─ nouns_reviewed / nouns_noreview（analyzer 名词，csv 无名词通道）
              ▼
{entities_reviewed, entities_noreview, nouns_reviewed, nouns_noreview}  → render_nlp_annotations（不变）
```

## 组件设计

### 1. config.py（PipelineConfig，:136）
- 新增 `ner_scope: str = "all"`（:165 附近，mirror `glossary_scope` 注释风格）：
  - `all`（默认）= 全书 csv 行聚合
  - `chapter` = 仅当前章 csv 行聚合
- 不做 Literal 校验（与 glossary_scope 一致，plain str）。

### 2. ledger.py（NER 域，新增 3 函数 + 改 2 签名）
- **`read_ner_candidates_csv(path) -> list[dict]`**：读 7 栏 `chapter,segment,occurrence,surface,label,reviewed,extra`；缺文件 → `[]`；畸形行（缺栏/类型错）跳过 + warn；`reviewed` 解析为 bool（`true/false/1/0`）。
- **`reviewed_surfaces_from_csv(rows, *, scope, chapter=None) -> set[str]`**：reviewed=true 行的 surface 集合；`scope="chapter"` 时先按 chapter 过滤。
- **`ner_entities_from_csv(rows, *, scope, chapter=None) -> dict`**：回传 `{"entities_reviewed", "entities_noreview"}`；按 surface 聚合（scope 过滤后）：
  - `occurrence_count` = 该 surface 行数（scope 内）
  - `label` = 首见行（row 顺序确定，文档化「多 label 冲突取首见」）
  - 行形状 `{surface, label, occurrence_count}`（render_nlp_annotations 消费形状，extractor.py:62-69）
- **`split_lexical_evidence(lexical_evidence, reviewed_surfaces: set[str])`**（改签名，ledger.py:557）：`manual_ner_entries: list[dict]` → `reviewed_surfaces: set[str]`；内部不再调 `reviewed_surfaces(manual_ner_entries)`，直接用传入 set。nouns 通道语义不变（surface ∈ reviewed set → reviewed）。
- **`aggregate_lexical_evidence(lexical_list, reviewed_surfaces: set[str])`**（改签名，ledger.py:591）：同上，lexicon 用。
- `reviewed_surfaces(manual_ner_entries)`（ledger.py:540）保留（apply-nlp/HanLP 路径仍用 manual dict），标记 `DEPRECATED by csv SSOT` 注释。

### 3. orchestrator.py（`_load_lexical_evidence`，:451-483 重写）
- 保留 sidecar 校验（`nlp_chapter_is_valid`，analyzer_id + dict_identity 契约）——nouns 通道仍需 nlp.json。
- 新增 csv 读取：`os.path.join(store.run_dir, "ner_candidates.csv")`（与 cli.py:1375 同路径）；缺文件 → 空 rows（entities 空，**nouns 仍从 lexical_evidence 流**——退化不杀名词）。
- `scope = self.config.pipeline.ner_scope`：
  - entities = `ner_entities_from_csv(rows, scope=scope, chapter=ci)`
  - reviewed set = `reviewed_surfaces_from_csv(rows, scope=scope, chapter=ci)`
  - nouns = `split_lexical_evidence(lexical_evidence, reviewed_set)` 的 nouns 两键
- **chapter scope stale 校验**：`surface ∈ 章节源文`（`"\n".join(s.source for s in chapter.segments)`，用 chapter_obj 或 store.load_chapter）；不在 → 跳过该 surface + `logger.warning`。all scope 跳过校验（extractor deterministic gate 兜底）。
- 回传 4-key dict（与 split_lexical_evidence 同形）→ `render_nlp_annotations` 零改动。

### 4. cli.py（`_lexicon_impl`，:1446）
- `aggregate_lexical_evidence(lexical_list, manual["ner"])` → 改用 csv：`reviewed_surfaces_from_csv(read_ner_candidates_csv(csv_path), scope="all")`。
- **显示不变保证**：csv reviewed=true 行 == manual dict surfaces（fix-nlp 同时写两者）；lexicon 仍以 lexical_evidence 为候选池（机制 A 过滤）→ 输出逐字不变。
- `manual_path` 读取保留（apply-nlp/HanLP 路径仍读 manual dict）。

## 边界与不做

- 不做：manual dict 删除、apply-nlp 改吃 csv、HanLP dict_tags、csv 加 tokens/tags 列、system prompt 静态化、Anthropic cache_control、lexicon 改机制 B（保持 A 保显示）。
- csv 覆盖完整性：若 csv 只覆盖部分章，chapter scope 会漏未记录章——接受（csv 由 fix-nlp 全章跑产生，完整性由用户流程保证）。
- 同 surface 多 label：取首见（文档化，不报错）。

## 验收映射

| 验收（prd） | 验证方式 |
|---|---|
| entities_reviewed = csv reviewed=true 行 | 单测 `ner_entities_from_csv` + orchestrator 集成测试 |
| all/chapter scope 切换 | 单测两 scope 输出差异 |
| chapter stale 跳过 + warn | 单测：surface 不在章节源文 → 跳过 + warning 捕获 |
| lexicon 显示不变 | 既有 test_cli lexicon 测试保持绿 |
| manual dict 路径仍工作 | 既有 apply-nlp/HanLP 测试保持绿 |
| ruff/pytest 绿 | `uv run ruff check trans_novel/ tests/` + `uv run pytest -q`（排除 test_nlp_real.py 并发资源竞争已知项） |

## 回滚

- 全部为增量改动：config 加字段（默认 all 不破坏现有）、ledger 加函数（签名改为向后不兼容——若需回滚，恢复 split/aggregate 旧签名 + orchestrator/cli 调用点即可）、orchestrator/cli 单点改动。无数据迁移、无 schema 变更。