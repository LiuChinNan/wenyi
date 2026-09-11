# PRD: `nlp-fix fix` 支持 `--canonical` 并合并 canonical edit

## 背景 / 问题
用户踩坑：`nlp-fix fix X --alias-to M` 在 M 未注册进 `canonical.json` 簇时**静默 no-op**
（输出 `canonical=False`），且 `--alias-to ''` 空值也是 no-op。要把 X 设为 master 必须额外跑
`canonical edit X --canonical X --type character`，割裂、易错。

用户要求（2026-09-11）：
1. `nlp-fix fix` 一条命令支持全部条件（注册 master + 链接 alias 一气呵成）。
2. 把 `canonical edit` 能力合并进 `nlp-fix fix`。
3. canonical 冲突时**检测 + 报错 + 给提示**，不再静默。
4. 新增 `nlp-fix fix --canonical` 作为 `canonical edit` 的内联替代。

## 需求
- **R1** `--canonical`（bool flag）：把 `<term>` 自身注册为 canonical/master 条目写入
  `canonical.json`（self-master）。簇由 `type` 推导（PERSON/CHARACTER → `characters`；
  其余 → `terms`），或 auto（同 `canonical edit` 逻辑）。
- **R2** `--canonical` 与 `--alias-to` 互斥；同时给 → 报错 Exit 2。
- **R3** `--alias-to <master>` 且 master 不在 `canonical.json` 簇 → **报错 Exit 2 + 提示**
  （提示运行 `nlp-fix fix <master> --canonical` 或 `canonical edit`）。不再静默 `canonical=False`。
- **R4** 冲突/旋转/守门：
  - `--alias-to` 指向非所属 master（source 已是别的 master 的 alias 且 ≠ 目标）→ 冲突 Exit 2。
  - `--canonical` 且 source 已是某 master 的 alias → **旋转提升**（source 成为新 master，
    旧 master 降为 alias，旧 master 的其余 aliases 搬过来）。
  - plain fix（无 `--canonical` 也无 `--alias-to`）且 term 已是某 master 的 alias →
    报错 Exit 2，提示加 `--canonical`。
- **R5** `--canonical` 幂等：对已 self-master 的 term 重跑 → 成功（重设 manual=true），不报错。
- **R6** 报错信息带可执行提示（给出确切修正命令）。
- **R7** `--no-db` 路径同样支持 `--canonical` 与冲突检测（canonical.json 是 sidecar，非 DB）。
- **R8** `canonical edit` 命令保留可用；其内核重构为共享 helper，使两处行为一致（合并意图）。
- **R9** 文档（usage.md / zh）更新 `--canonical` 说明与冲突行为；修订先前新增的 gotcha 注释。

## 不做（边界）
- 不改动 `canonical edit` 的对外语义（仍是显式改挂工具）。
- 不改数据模型 / schema（canonical.json 结构不变）。
- 不做 `--canonical <name>` 取值形态（用户示例为裸 flag；取值场景仍用 `canonical edit`）。
- 不碰 export/import（上一批任务已完成）。

## 验收（可观测）
- **A1** `nlp-fix fix B 波多江秀一 --type PERSON --male --canonical` →
  `canonical.json` 的 `characters` 含 `波多江秀一`（manual=true），输出显示已注册（非 False）。
- **A2** `nlp-fix fix B X --alias-to 未註冊master` → Exit 2，提示含
  `nlp-fix fix 未註冊master --canonical`。
- **A3** X 已 alias→M1 后，`nlp-fix fix B X --alias-to M2` → Exit 2，提示冲突（已连 M1）。
- **A4** X 已 alias→M1 后，`nlp-fix fix B X --canonical` → 旋转提升：
  X 成为新 master，M1 降为 X 的 alias，M1 的其余 aliases 搬到 X。
- **A5** 对已 self-master 的 X 重跑 `--canonical` → 成功（幂等）。
- **A6** 新增测试覆盖 A1–A5（单元，构造临时 run_dir + canonical.json）。
- **A7** `ruff` 绿；`pytest tests/test_nlp_fix_io.py` 全绿（含上一批）。
