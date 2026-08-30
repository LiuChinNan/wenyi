# Merge v0.4 add-on commands into v0.5 workflow

## Goal

将用户 v0.4 的 add-on 实现（style layer + polish + review）从 `Orchestrator` legacy 迁移到 service / CLI 直呼路径，使 `PipelineRuntime` 成为唯一 agent 持有者，且 add-on 在 `Orchestrator` 被删除（unify 任务）后依然可用。

## Background / Confirmed Facts

- 分支 `my-v0.5.1` = v0.5.1 + merge `feat-v0.4.1`（209c style layer）+ 4 port checkpoint，仅本地未 push。
- **CLI 命令面已完全合併**：`cli.py` 在 `feat-v0.4.1` 与 `my-v0.5.1` 间 diff 为空。
- **nlp/glossary/canonical 命令已直连 v0.5 模块，无功能缺口**（符号已验证）：`apply-nlp`/`fix-nlp`/`lexicon` → `.nlp.ledger`(MANUAL_DICT_FILE:377, load_manual_dicts:503) / `.nlp.refine`(escape_ner_attr:49, escape_ner_text:88, locate_surface_occurrence:689, render_source_annotated:794)；`glossary-*`/`canonical-*` → `.glossary.store`/`.refiner`/`.merge`/`.agents.glossary_reviewer`。
- **唯一硬 bug**：`report` 命令 `cli.py:2910` 读 `s['backtranslation_issues']`，但 `assemble/report.py:32-42` 的 `summary` 无此键 → 每次 `report` 必 `KeyError`；bt_issues 写入端已存在（orchestrator.py:3791 / translation.py:510）。
- **呼叫图（grep 验证，所有权切分干净）**：
  - style layer（`_build_understanding`:2784 + ~12 callee）仅经 `PreparationService.ensure_understanding`（preparation.py:299）可达；`understanding_fn` 缝在 preparation.py:39，现由 orchestrator.py:201 注入 lambda。
  - `review`：`cli.py:1705` → `orch.run_review` → `ReviewService` + legacy callback lambda 回 `_review_chapter`（orchestrator.py:214, review_workflow.py:260）。
  - `polish`：`cli.py:2075` → `orch.run_polish`:770 唯一呼叫；无 `PolishService`，`Polisher` 是 Agent（agents/polisher.py:94），`polish_run.py` 有 `PolishRunStore`/`PolishOutcome`。
- `pipe_all.sh` 实际只跑 `prepare`；nlp/glossary/polish/review 是手动互動工具。

## Requirements

- **A 阶段（最小功能合并）**：修 `report` KeyError（移植 bt_issues 聚合）；smoke 验证 nlp/glossary 命令可载入（已静态确认符号）。不改动 Orchestrator 结构、不动路由。
- **B 阶段（add-on 脱离 Orchestrator，本 task 拥有）**：
  - B1 `review` → `ReviewService` 纯路径（删 orchestrator.py:211-215 legacy callback 注入；CLI 直呼 `ReviewService.run_session`；`_review_chapter`:332 标 DEPRECATED）。
  - B2 `polish` → 新建 `PolishService`（pipeline/polish.py，持 runtime + `Polisher` Agent + `PolishRunStore`）；CLI `polish` 直呼；`run_polish`:770 标 DEPRECATED。
  - B3 style layer → 新建 `UnderstandingService`（pipeline/understanding.py，持 runtime + analyzer/synopsizer）；迁入 `_build_understanding` 及其 ~12 callee；`preparation.py:39` `understanding_fn` 默认指向它，删 orchestrator.py:200-202 注入；原方法标 DEPRECATED。
- **与 unify 任务协调**：本 task 拥有 style layer + `run_polish` + `_review_chapter`；unify 拥有 `_process_batch`/`_translate_chapter`/`_resume_batches`/`_apply_language`、双 Store 调和、`backtrans` 同步、最终删 `Orchestrator` 类。**本 task B（尤其 B3）必须先于 unify 删类。**

## Acceptance Criteria

- [ ] A：`report` 命令正常运行产出含 `backtranslation_issues` 的 summary，无 KeyError（`uv run trans-novel report <input>` 跑通；`uv run pytest -q -k report`）。
- [ ] A：nlp/glossary 命令可载入（`uv run trans-novel apply-nlp --help` 等不报 import 错）；`uv run ruff check .` 通过。
- [ ] B1：`review` 经 `ReviewService` 纯路径，shadow overlay 产出与 legacy 路径一致（`uv run pytest -q -k review`）。
- [ ] B2：`polish` 经 `PolishService`，等长契约与快照回滚语义不变（`uv run pytest -q -k polish`）。
- [ ] B3：`prepare` 经 `UnderstandingService` 产出 bible/canonical/style notes 与迁移前一致（`uv run pytest -q -k "understanding|prepare|style"`）。
- [ ] 全程 `uv run ruff check .` + `uv run pytest -q` 基线不退化（1301 passed / 77 failed / 12 skipped；5 个 `test_architecture_boundaries` 故意失败预期反转绿）。

## Out of Scope

- 删 `Orchestrator` 类、删其核心 legacy 方法（_process_batch/_translate_chapter/_resume_batches/_apply_language）——属 unify。
- 收敛 `assemble`/`qa`/`status` 双路径、双 Store 分叉（`pipeline.review_evidence` vs `review.evidence`）、`runtime.backtrans` 同步——属 unify。
- 回移植 `glossary/store.py` 的 feat-v0.4.1 分歧。
- `config chat_template_content`（vLLM thinking 透传）仅当用户用 vLLM 才处理，暂不在本 task。
