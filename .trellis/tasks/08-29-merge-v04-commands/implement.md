# Implement: Merge v0.4 add-on commands into v0.5 workflow

## Execution Order

A 阶段（最小功能合并）先作、独立 commit；B 阶段按「review → polish → style layer」顺序，每步独立 commit + 验证。

---

## Phase A — 修 report bug + smoke

### A1. 修 `report` KeyError
- 文件：`trans_novel/assemble/report.py`（`build_report`，:11-42）
- 来源：`chapter.meta["backtranslation_issues"]` 写入端已存在（orchestrator.py:3791 / translation.py:510）。
- 改动：`summary` 增加 `backtranslation_issues` 计数（遍历 chapters 累加 `chapter.meta.get("backtranslation_issues", [])` 长度），不引入新 fallback。
- 验证：`uv run trans-novel report <已完成书>` 不再 KeyError；`uv run pytest -q -k report`。

### A2. smoke 验证 add-on 命令可载入
- `uv run trans-novel apply-nlp --help` / `fix-nlp --help` / `lexicon --help` / `glossary-review --help` / `canonical list --help` 不报 import 错（符号已静态确认：ledger.py:377,503 / refine.py:49,88,689,794）。
- 验证：`uv run ruff check .` 通过。

---

## Phase B — add-on 脱离 Orchestrator

### B1. review → ReviewService 纯路径（最小证明点）
- 删 `orchestrator.py:211-215` 的 `review_fn` legacy callback 注入。
- `review_workflow.py:260` 改为使用 `ReviewService` 自身逐章实现（移除对 orchestrator `_review_chapter` lambda 的依赖）。
- `cli.py:1705-1727` `review` 改为直呼 `ReviewService.run_session`（参照 `assemble`/`qa` 直呼模式）。
- `orchestrator.py:332` `_review_chapter` 标 `DEPRECATED`（不删，待 unify 清理）。
- 验证：`uv run pytest -q -k review`；构造案例比对 shadow overlay 产出与现 legacy 路径一致；`uv run ruff check .`。

### B2. polish → 新建 PolishService
- 新文件 `trans_novel/pipeline/polish.py`：`class PolishService(PipelineRuntime)` 取 `runtime.polisher` Agent + `PolishRunStore`（pipeline/polish_run.py 已存在）。
- 从 `orchestrator.py:770` `run_polish` 抽逻辑（等长契约、polishes/ before 快照回滚语义保持）。
- `cli.py:2059-2075` `polish` 改为 `PolishService(runtime).run(input, chapter, mode, full, progress)`，返回结构对齐现 `result/run_dir/summary`（`cli.py:2080-2090` 消费不变）。
- `orchestrator.py:770` `run_polish` 标 `DEPRECATED`。
- 验证：`uv run pytest -q -k polish`；`uv run ruff check .`。

### B3. style layer → 新建 UnderstandingService
- 新文件 `trans_novel/pipeline/understanding.py`：`class UnderstandingService` 持 `runtime`，复用 `runtime.analyzer`/`runtime.synopsizer`。
- 将 `orchestrator.py` 的 `_build_understanding`:2784 及其 callee（`_map_chapter_evidence`/`_accumulate_evidence`/`_render_accumulated`/`_finalize_bible`/`_reconcile_bible`/`_finalize_style`/`_collect_style_notes`/`_build_canonical_maps`/`_reduce_terms_v2`/`_sync_glossary_aliases`/`purge_meta_evidence`/`_plan_meta_purge`/`_translate_titles`）整组迁入。
- **实现前先验证呼叫图**：确认这些方法仅经 `PreparationService.ensure_understanding` 可达（grep 已初步确认；实现时再核 `_translate_chapter` 等是否间接调用）。若有跨所有权 caller，补边界处理后再搬。
- `preparation.py:39` `understanding_fn` 默认改为 `UnderstandingService(runtime).build`；删 `orchestrator.py:200-202` 注入。
- 原 orchestrator 方法标 `DEPRECATED`（不删，待 unify 清理空 façade）。
- 验证：`uv run trans-novel prepare <书>` 跑通且产物（bible/canonical/style notes）与迁移前一致；`uv run pytest -q -k "understanding|prepare|style"`；`uv run ruff check .`。

---

## 验证指令（每步后）

```bash
uv run ruff check .
uv run pytest -q
```

基线（my-v0.5.1）：1301 passed / 77 failed / 12 skipped。77 = 58 既有 env + 5 `test_architecture_boundaries` 故意失败（重构后预期反转绿）+ 14 既有。A/B 完成后这 5 个预期转绿，其余 77 不受本 task 影响（除非触及）。

## Review Gates

- 每阶段完成后跑 `code-review` skill（或 `trellis-check`）审 specs + 行为不变性。
- 最终全范围 `trellis-check` 收尾。

## Rollback Points

| 步骤 | 回滚方式 |
|---|---|
| A1 | 还原 report.py |
| B1 | 恢复 callback 注入（review_fn） |
| B2 | CLI 改回 `orch.run_polish` |
| B3 | `understanding_fn` 重新注入 `_build_understanding`；旧方法已保留未删 |

## 与 unify 任务的协调

- 本 task B 完成（尤其 B3）后，unify 才可删 `Orchestrator` 类——此时 style layer 已在 `UnderstandingService`，不会被误删。
- 方法所有权：本 task = style layer + `run_polish` + `_review_chapter`；unify = 其余 legacy + 双 Store + backtrans + 删类。互不重叠编辑。
