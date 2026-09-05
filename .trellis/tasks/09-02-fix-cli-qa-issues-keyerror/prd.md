# fix cli qa_issues KeyError on --no-qa

## Goal
修复 `trans_novel translate --no-qa`（及 `pipe_p1.sh`）在收尾阶段崩溃 `KeyError: 'qa_issues'` 的问题，使 `--no-qa` 路径与默认带 QA 路径一致完成并打印摘要。

## Requirements
- 当 `do_qa=False` / `--no-qa` 时，`Orchestrator.run_all` / `_finish_steps_locked` 返回的 `result` 仍需被 CLI 安全消费，不抛 KeyError
- CLI 摘要行 `一致性问题 X 项` 在无 QA 时显示 0 项（而非崩溃）
- 不改变带 QA 时的行为（有 QA 时仍正确显示实际数量并保留 `report["consistency_issues"]` 注入）
- 保持 `pipe_p1.sh` 的 `--no-polish --no-review --no-qa` 全链路可跑通

## Constraints
- 最小改动：仅修契约不一致，不重构步骤编排
- 不新增输出文件/格式，不改 `state/` 结构
- 对齐现有测试 mock 形状（`tests/test_cli.py` 已预期 `qa_issues: []`）

## Acceptance Criteria
- [ ] `uv run trans_novel translate --no-qa <epub>` 完成且不抛 `KeyError: 'qa_issues'`，控制台打印 `一致性问题 0 项`
- [ ] `uv run trans_novel translate <epub>`（默认带 QA）仍显示正确数量
- [ ] `pytest tests/test_cli.py -k translate` 通过（或至少与改动相关用例通过）
- [ ] `ruff check trans_novel/cli.py trans_novel/pipeline/orchestrator.py` 无新增告警

## Notes
- 根因：`orchestrator._finish_steps_locked` 仅在 `"qa" in steps` 时写入 `result["qa_issues"]`，`cli._translate_impl_or_raise:541` 无条件 `result['qa_issues']`
- 证据：`pipe_p1.sh: uv run trans_novel translate --no-polish --no-review --no-qa` 触发；`state/全人類..._All` 为现场语料（翻译已完成，复现需看收尾阶段）
