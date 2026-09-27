# Implement：refine apply 修复执行计划

## 有序清单

1. 后端截断：`trans_novel/glossary/refiner.py` 加 `NOTE_MAX_LEN=64`，
   `apply` 内 `note[:64]`。验证：既有 `test_glossary_agents.py` refine 用例通过。
2. prompt 双轨：`trans_novel/agents/prompts.py:1065,1074-1075` 输出规约
   `note≤64` + `rationale` 长理由不入库。不新增 prompt 测试，
   跑既有 `test_refine_alias_group.py` + `test_glossary_agents.py` 回归。
3. web handler：`trans_novel/speech_web.py`
   `_handle_glossary_refine_apply` 加 `note_only` 处理 + `note_truncated`
   响应 + `ValueError→400` 包错。验证：`test_speech_web.py` refine 相关用例。
4. 前端类型：`frontend/src/types.ts` `RefineProposal` 不动，
   `RefineApplyResult` 加 `note_truncated: boolean`；
   `frontend/src/api.ts` `refineApply` 加 `noteOnly` 参数。
5. 前端流程：`RefineChat.tsx` 拆 `useEffect`（清提案只跟 `term`）、
   stale 提示条、冲突文案 + “仅写备注/别名”次按钮 + 截断警告。
   验证：`tsc` + 相关 `vitest`（`App.test.tsx`/`GrepScroller.test.tsx` refine mock
   需补 `note_truncated` 字段）。
6. 全量验证：`uv run ruff check trans_novel tests`、
   `uv run pytest tests/test_glossary_agents.py tests/test_refine_alias_group.py -q`、
   refine 相关 `test_speech_web.py` 用例、前端 `tsc --noEmit` + `vitest` 相关文件。
7. 手工验收（按 prd Acceptance Criteria）：`パイズリ` 重研究→确认 `note` 落库；
   无关词写入后提案卡不消失；`target` 不同确认显示冲突指引；假名 `target`
   确认回 400。

## 风险文件/回滚点

- `speech_web.py` handler：改前确认 400/409 分支现有测试覆盖；
  回滚即 revert 本 handler diff。
- `refiner.py apply`：签名不动，只加截断；CLI 路径行为变化仅 `note` 长度。
- `RefineChat.tsx`：纯展示逻辑，回滚不影响后端契约（新增字段可选）。
- 全局 revision 契约不动，无迁移。

## task.py start 前检查

- `implement.jsonl` / `check.jsonl` 已有真实条目（本次已配）。
- 用户已评审 `prd.md` + `design.md` + 本文件。
