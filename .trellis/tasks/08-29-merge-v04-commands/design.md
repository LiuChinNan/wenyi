# Design: Merge v0.4 add-on commands into v0.5 workflow

## Goal

将用户 v0.4 的 add-on 实现（style layer + polish + review）从 `Orchestrator` legacy 迁移到 service / CLI 直呼路径，使 `PipelineRuntime` 成为唯一 agent 持有者，且 add-on 在 `Orchestrator` 被删除（unify 任务）后依然可用。

## Non-Goals

- 不删 `Orchestrator` 类本身、不删其核心 legacy 方法（`_process_batch` / `_translate_chapter` / `_resume_batches` / `_apply_language`）——这些属 unify 任务。
- 不收敛 `assemble`/`qa`/`status` 双路径（属 unify）。
- 不处理双 Store 分叉（`pipeline.review_evidence` vs `review.evidence`）、`runtime.backtrans` 同步——属 unify。
- 不回移植 `glossary/store.py` 的 feat-v0.4.1 分歧。

## Current State (实证)

- `PreparationService` 已有注入缝 `understanding_fn: Callable | None`（preparation.py:39），现由 orchestrator.py:201 注入 `self._build_understanding` lambda。
- style layer 方法群（orchestrator.py）：`_build_understanding`:2784 → `_map_chapter_evidence`:2851 / `_accumulate_evidence`:1420 / `_render_accumulated`:1366 / `_finalize_bible`:2973 → `_reconcile_bible`:1513 + `_finalize_style`:1842 + `_collect_style_notes`:2319 / `_build_canonical_maps`:1480 / `_reduce_terms_v2`:2090 / `_sync_glossary_aliases`:2203 / `purge_meta_evidence`:1981 / `_plan_meta_purge`:1916 / `_translate_titles`:3010。
- 呼叫图（已 grep 验证）：上述方法**仅**经 `PreparationService.ensure_understanding`（preparation.py:299）可达；`_review_chapter`:332 仅经 `ReviewService` 注入的 lambda（orchestrator.py:214，review_workflow.py:260）；`run_polish`:770 仅经 `cli.py:2075`。
- `ReviewService`（review_workflow.py:255）已存在且完整；`Polisher` 是 Agent（agents/polisher.py:94），无 `PolishService`；`polish_run.py` 有 `PolishRunStore`/`PolishOutcome` 阶段存储。
- 唯一硬 bug：`report` 命令 `cli.py:2910` 读不存在的 `backtranslation_issues` 键（assemble/report.py:32-42 无此键）。

## Target Architecture

```
CLI (cli.py)
 ├─ prepare            → PreparationService.prepare → ensure_understanding
 │                        → UnderstandingService.build (新，取代 understanding_fn lambda)
 ├─ translate          → Orchestrator.run (unify 范围；本 task 不动其翻译路径)
 ├─ review             → ReviewService.run_session  (直呼，删 legacy callback)
 ├─ polish             → PolishService.run          (新 service，CLI 直呼)
 ├─ prepare-nlp/...    → .nlp.* (已直连 v0.5，不动)
 └─ glossary-*/canonical-* → .glossary.* (已直连 v0.5，不动)

PipelineRuntime  ──持有 8 agents──▶ 各 Service 经 runtime 取 agent
```

### Relocation Map（方法 → 目的地）

| 原位置 (orchestrator.py) | 目的地 | 说明 |
|---|---|---|
| `_build_understanding` + 其 ~12 个 callee | **新 `UnderstandingService`**（pipeline/understanding.py） | 持 runtime，复用 runtime.analyzer/synopsizer；`PreparationService.understanding_fn` 改为指向它（或成默认实现移除注入） |
| `run_polish`:770 (+ 内部 polish 逻辑) | **新 `PolishService`**（pipeline/polish.py） | 持 runtime，用 `runtime.polisher` Agent + `PolishRunStore`；CLI `polish` 直呼 |
| `_review_chapter`:332 (+ 被 callback 包的逻辑) | **`ReviewService` 既有路径** | 删除 orchestrator.py:211-215 的 legacy callback 注入，CLI `review` 直呼 `ReviewService.run_session` |

### 关键契约 / 接缝

1. **understanding_fn 缝**（preparation.py:39）：`UnderstandingService.build(store, progress)` 签名对齐现有 lambda `(store, progress=None) -> str`。迁移后 `PreparationService.__init__` 默认 `understanding_fn = UnderstandingService(runtime).build`，移除 orchestrator 注入（orchestrator.py:200-202 删除）。
2. **ReviewService sole path**：删除 orchestrator.py:211-215 的 `review_fn` 注入与 `review_workflow.py:260` 对该 lambda 的依赖；`ReviewService` 用自身实现。`_review_chapter` 方法标记 `DEPRECATED` 并在 unify 删除。
3. **PolishService 新契约**：`PolishService(runtime).run(input, chapter, mode, full, progress)` 返回结构对齐 `orch.run_polish` 现有返回（result/run_dir/summary），保证 `cli.py:2080-2090` 消费不变。
4. **agent 取用**：所有 service 经 `self._runtime.polisher` / `.analyzer` 等取 agent，不新建（runtime 唯一持有，符合 Direction B）。

### 与 unify 任务的方法所有权切分

- **本 task 拥有**：style layer 方法群、`run_polish`、`_review_chapter`（迁移后标 DEPRECATED）。
- **unify 拥有**：`_process_batch` / `_translate_chapter` / `_resume_batches` / `_apply_language`、双 Store 调和、`backtrans` 同步、最终删除 `Orchestrator` 类与空 façade。
- **顺序约束**：本 task 的 B 切片（尤其 style layer 搬离）**必须先于** unify 删除 `Orchestrator`。本 task 完成后，`_build_understanding` 等方法已不在 Orchestrator，unify 删类时不会误删 add-on 逻辑。两任务按方法所有权互不重叠编辑。

## Migration & Rollback

- 每步独立 commit，便于回滚：
  1. `report` bug fix（独立、零风险）。
  2. review 迁 ReviewService（删 callback）——回滚 = 恢复 callback 注入。
  3. polish 迁 PolishService——回滚 = CLI 改回 `orch.run_polish`。
  4. style layer 迁 UnderstandingService——回滚 = `understanding_fn` 重新注入 `_build_understanding`，旧方法保留（先标 DEPRECATED 不删，待 unify 清理）。
- 不删任何方法直到其调用方全部迁移完成（最小化修改原则）。

## Risks

- **假设验证**：上述「仅经 ensure_understanding 可达」基于 grep；实现时需再次确认 `_build_understanding` 无其它隐藏 caller（如 `_translate_chapter` 是否间接调用 style 方法）。若有跨所有权 caller，需在 implement.md 补该边界处理。
- **ReviewService 完整性**：移除 callback 后须确认 `ReviewService` 产出与现 legacy 路径一致（shadow overlay 行为不变）。用既有 review 测试 + 构造案例比对。
- **PolishService 新建成本**：需从 `run_polish` 抽逻辑，保持等长契约与快照回滚语义（polishes/ before 快照）。
