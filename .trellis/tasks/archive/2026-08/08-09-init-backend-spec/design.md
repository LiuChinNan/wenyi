# Init backend AI guidelines — Design

> 本文档是 geju 格局判断 + goudi 落地决策的落盘。证据来源: `research/backend-conventions.md`。

## 格局判断 (geju)

**Thesis**: 5 个模板文件与代码库真实维度一一对应——保留文件结构，把模板骨架替换成"以代码库真实机制为锚的可执行契约"；不适配的模板小节直接改写；`index.md:38` 的 "docs in English" 是模板惯性而非契约，已被中文决策覆盖。

**置信度**: high。证据充分（recon 覆盖全部 5 个维度），无外部契约约束 spec 格式。

**The Trap（继承约束）**: 模板骨架（Overview / 通用小节 / "To be filled"）+ English 指令。判定：**非真实约束**——内部 AI 规范无外部读者、无 API 承诺、无持久化数据依赖 → 改写而非顺从。

**High-格局方向**: spec 文件 = AI 的**可执行契约**（该写什么 / 禁止写什么），每条规则带真实 `file:line` 锚点 + 代码片段 + 语言中文，与代码库一致。

**Frame-Opening Move（Zero-Legacy Thought Experiment）**: 若今天从零写规范、无视模板，会写什么？答：JSON state 持久化、events.jsonl 事件日志、协议错误 code、CLI exit-code 边界、无 ORM 现实——全是模板没提的。→ 模板骨架是"通用项目"的投影，本项目要写"本项目"的投影。

**Kill List**:
- `error-handling.md` 的 "API Error Responses" 小节 → 本程序是 CLI 非 API → 改写为 "CLI 边界与退出码"
- `index.md:38` "All documentation should be written in English" → 中文
- 全部 "(To be filled by the team)" 占位
- `database-guidelines.md` 的 ORM/迁移预设 → 改写为 "无 ORM：sqlite3 stdlib + JSON state" 现实
- 不新增 frontend 层、不改 guides/、不建双语版本

**Bold Take**: 规范里写"禁止引入 ORM/迁移框架"这类反模式，比写"用 X 库"更有约束力——AI 看到禁止项才不踩坑。

## Options

| 路径 | 判定 |
|---|---|
| 保守：填占位、保留英文+模板小节名 | 保留错误形状（API 小节不存在、英文与代码脱节） |
| **Clean target：中文 + 代码库真值 + 改写不适配小节** | ✅ 推荐 |
| Staged：中文但保留模板小节名 | 小节名误导（"API Error Responses" 无对应物） |

## 内容契约

- Overview：一句说明 + 该维度在本项目的真实机制
- 每个主要规则：`file:line` 锚点 + 短代码片段（真实代码，非理想）
- Common Mistakes / 禁止模式：真实反模式（证据支撑）
- 语言：中文；代码标识符、命令、文件名保持英文原样
- 证据不足的 section：显式写"待补充"，**禁止编造**

## 落地映射（5 文件）

| 文件 | 核心内容（来自 recon 证据） |
|---|---|
| `directory-structure.md` | 单包结构、feature-first 分层（ingest/llm/agents/glossary/pipeline/assemble/postprocess）、入口 cli.py、config.yaml、state/与 output/ 运行时目录 |
| `database-guidelines.md` | 无 ORM/Postgres；sqlite3 stdlib glossary（store.py:18-24 表+中文常量）；RunStore JSON（runstore.py:132-138 原子写、52-78 锁、manifest 断点续跑）；snake_case 命名；禁止模式：引入迁移框架 |
| `error-handling.md` | 异常层级（ingest/errors.py）；协议错误 = ValueError 子类 + 稳定 snake_case code；CLI 边界 exit(1)/exit(2)（cli.py:268-270,205）；agent 默认回退 + `_RAISE`（agents/base.py:15-86）；tenacity 选择性重试 + 原始错误上抛（retrying.py:272） |
| `logging-guidelines.md` | stdlib logging 仅 2 处且未配置；真实通道 = Rich console + `events.jsonl` 事件日志（runstore.py:290-307）；sink 注入 `set_event_sink`（cli.py:767）；敏感信息剥离 `_error_fields()`（retrying.py:197-204） |
| `quality-guidelines.md` | ruff E/W/F/I line-length 100 ignore E501（pyproject.toml:38-46）；pytest 离线 20 文件；CI py3.10/3.12 uv；命名约定 + `__future__ import annotations` + 中文注释约定；conventional commits with scope |

## 兼容性 / 回滚

- 纯文档任务：无代码、无数据、无部署影响。回滚 = `git checkout .trellis/spec/`。
- 唯一风险 = 内容失真（编造约定）→ 由 check 阶段对照 `research/backend-conventions.md` 兜底。