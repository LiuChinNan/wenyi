# PRD / 架构对抗性审查

## Verdict

**GO，按修正后的单书审校垂直切片实现。** [INFERRED, HIGH] 用户问题不是“给 CLI 加网页”，而是让不读日文的审校者持续阅读繁中上下文、基于角色证据做可回溯的说话人判断。PRD 的完整章节阅读、行内决策、联动 inspector、Meld marker 与显式 batch save 都直接服务此闭环。

## 第一性原理

| 不可协商事实 | 设计结论 |
| --- | --- |
| 状态由 `RunStore` 管理，`lock()` 串行化全书写入，`save_chapter()` 原子替换 JSON。`trans_novel/pipeline/runstore.py:97-100,404-422` | Web 层只能投影和调用 RunStore；不得复制状态目录写入逻辑。 |
| `confirmed`/`mixed` 会被归因跳过；没有 status 的引号段可被重新归因。`trans_novel/agents/dialog_attribution.py:342,358-370,463-500` | confirmed 是人工锁；narration 清键只是当前快照清除，不能伪称永久结论。 |
| 章节角色筛选是现有 SSOT，且调用时会写 fallback event。`trans_novel/agents/char_index.py:177-214` | API 必须复用筛选算法但传入无副作用 sink，保证 GET 真只读。 |
| 当前 `speech fix` 在全书锁内合并 meta、保存章节、追加事件。`trans_novel/cli.py:2587-2611,2679-2697` | batch 应一次章节保存、逐操作事件，且明确不承诺跨 JSON/JSONL 事务。 |

## 格局判断（geju）

**Clean target**：`speech` 是单书、面向人工判断的审校表面；浏览器不是另一个翻译平台。保留一个深 `speech_web` 边界，删除“复制 InkOS project/state/server”和“持久草稿/审校 DB”的方向。InkOS 可提供构建、CSS token 和信息布局参考，不能成为运行时依赖或数据模型。[INFERRED, HIGH]

**首个可证伪点**：一个 fixture 章节经 GET 后，页面可持续显示所有段落；发一个 `assign` batch 后仅目标三键变化、其它 meta 不变、只追加兼容事件。若不能在不引入新状态文件/DB 的前提下做到，暂停 UI 扩展，先重审服务边界。

## 落地审查（goudi）

最小垂直切片是：`speech web` 启动 → GET 全章节 + roster → 一个行内 assign → 显式 save → reload 验证。第一片不做主题、路由泛化、跨书切换、协作、服务端草稿或未来批处理规则。成功证据是 Python API 契约测试和前端完整 DOM/dirty save 测试；失败信号是 stale chapter 覆盖、GET 写 event、或静态服务越出 asset 根。

## 架构审查（hai-architecture）

| 选择 | 结论 | 红队攻击 / 防御 / 剩余风险 |
| --- | --- | --- |
| CLI 内嵌 HTTP 逻辑 | **Delete** | 攻击：CLI 成为 HTTP、静态、投影、mutation 的混合体；防御：CLI 仅启动，`speech_web` 隐藏协议与保存规则；风险：新模块需维持窄 public surface。 |
| `speech_web.py` | **Keep** | 攻击：可能只是 middle man；防御：它集中 revision、roster canonicalization、全量验证、静态安全和 API 错误语义，调用者无需知道；风险：禁止演变为通用 workflow server。 |
| `frontend` 易失 dirty map | **Keep** | 攻击：关页丢改动；防御：用户明确 no auto draft，dirty 确认是唯一可见保护；风险：浏览器强退不可恢复。 |
| 新 review DB / draft JSON / session | **Delete** | 攻击：表面上便于恢复；防御：没有用户需求且会制造第二状态源；风险：若将来要求跨日草稿，需独立需求与状态设计。 |
| revision hash | **Keep** | 攻击：本机单用户不需要；防御：现有 CLI/pipeline 可同时写状态，whole-chapter save 的静默覆盖有真实路径；风险：409 需保留前端草稿并要求刷新。 |

## 对抗性发现与修复

1. **已修复：marker 定义冲突。** “所有非 confirmed”会纳入 `mixed`，但 `mixed` 是现有归因锁且首版无多说话人操作。PRD 改为仅 `auto`/`unresolved`，mixed 仅显示/筛选。
2. **已修复：alias 批量确认失败。** 归因白名单允许 aliases（`dialog_attribution.py:372-373,479-481`），原 confirm 只接受 canonical source。现要求把唯一 alias 规范化为 canonical source；歧义/未知 alias 拒绝。
3. **已修复：GET 隐性写 event。** `select_chapter_characters` fallback 会调 injected logger（`char_index.py:204-209`）。设计改为 read projection 的 no-op sink，并测试 events 不变。
4. **待实现守卫：静态路径。** localhost 不是文件读取授权；handler 必须根目录约束并禁止 API fallback 到 SPA。

## Code-review 两轴预审

**Standards：** 规划符合 backend 的 RunStore 锁与原子 JSON 要求（`.trellis/spec/backend/index.md:86-97`），并保留 JSONL 事件格式（`logging-guidelines.md:40-58`）。实现阶段须验证 ruff、pytest 及跨层 state 契约。

**Spec：** PRD 到 design/implement 已覆盖固定单书、全章可见、中文主阅读、行内选择/联动角色证据、highlight-only filter、marker 导航、显式 batch、旁白清键和只写 state。尚无实现 diff，不能执行代码 hunk 审查；实现后以 PRD 为 Spec 轴、backend spec 为 Standards 轴重跑。

## 不审查范围

不审查 InkOS 内部质量、LLM 归因准确率、翻译质量、远程部署或多人协作；它们不属于此 PRD。
