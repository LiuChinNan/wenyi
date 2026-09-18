# 技术设计：本地说话人审校 Web UI

## 边界与运行形态

`uv run trans-novel speech web <源文件>` 复用 `_runstore_for()` 推导唯一书籍，创建仅绑定 `127.0.0.1` 的标准库 HTTP 服务；成功监听后打开浏览器。它不调用 LLM，必须不触发 CLI API 凭据检查。

`frontend/` 是 React + Vite + Tailwind 源码。用户显式执行 `pnpm install && pnpm build` 后，构建产物写入 `trans_novel/web_static/`，随 Python 包发布。服务仅提供此静态 SPA 和同源 JSON API；不使用 CORS、认证、session、数据库或服务端草稿。

`vendor/github.ai.novel.inkos/` 只作实现模式参考。其翻译项目 API、状态目录、依赖和代码不得耦合或写入。

## 模块责任

| 模块 | 责任 |
| --- | --- |
| `trans_novel/cli.py` | 注册 `speech web`、参数校验、调用 `_runstore_for()`、启动服务。 |
| `trans_novel/speech_web.py` | 单书 JSON 投影、输入验证、revision、批量 mutation、静态/HTTP handler。 |
| `trans_novel/pipeline/runstore.py` | 既有持久化唯一入口：全书锁、章节原子保存、事件追加。不得复制。 |
| `frontend/` | 易失 UI 状态：章节、筛选、marker、角色焦点、dirty operations、保存错误。 |
| `trans_novel/web_static/` | 已构建前端资产；缺少 `index.html` 时拒绝启动并给出构建指引。 |

## API

服务只暴露启动源文件推导出的书籍。

| 方法 | 路径 | 返回/作用 |
| --- | --- | --- |
| `GET` | `/api/v1/book` | 固定书籍的只读名称与章节摘要（含每章 `unconfirmed_count`）。 |
| `GET` | `/api/v1/chapters/{chapter}` | 按顺序的全部 segments、该章节 roster、review 计数、revision。 |
| `POST` | `/api/v1/chapters/{chapter}/speaker-batch` | 验证并原子应用一组说话人操作。 |

book 章节摘要含 `index/title/status/unconfirmed_count`；后者由章节现存 `meta.status in {"auto", "unresolved"}` 计数，服务端读取章节计算，不可从 manifest status 推断。章节响应保留 `segment.index/source/target/kind/meta`，包括旁白；不把完整 `analysis.json` 发送浏览器。roster 使用既有 `select_chapter_characters()`，但为 GET 注入无副作用 event sink，避免章节读取追加 JSONL。投影角色的 canonical `source`、`target`、`aliases`、`reading`、`gender` 与可展示的语体资料。

`revision` 是章节序列化内容和实际 roster 的规范 JSON hash。每个保存请求携带该值；服务在 `RunStore.lock()` 内重读并重算，不匹配返回 `409 stale_revision`，不写入。

## 批量操作契约

请求体：`{revision, operations}`。每个 `segment_index` 只能出现一次，所有操作必须先验证；任一错误则零章节写入、零事件。

| action | 约束 | 元数据效果 |
| --- | --- | --- |
| `confirm` | 段有 attribution state，且当前 speaker 是非空 roster `source` 或唯一 alias | 规范化写为 canonical `source`、`status="confirmed"`，保留既有 `conf`。 |
| `assign` | 段有 attribution state，且 speaker 是本章 roster canonical `source` | 写 speaker、`conf=1.0`、`status="confirmed"`。 |
| `narration` | 段有 attribution state，且不是 `mixed` | 删除 `speaker`、`conf`、`status`，保留其它 `meta`。 |

attribution state 是 `meta` 含任一 `speaker`、`conf` 或 `status` 键；`speaker=null, status="unresolved"` 仍属可编辑对话。无 attribution state 段是只读正文，服务必须在验证阶段拒绝全部三种 action，且保持零写入、零事件。`mixed` 仅显示/筛选，且不在默认 marker 队列；首版不能单人指派、标旁白或批量确认。`narration` 不产生人工锁：以后自动归因可重新发现带引号段。成功请求在一次 `save_chapter()` 后为每个操作追加兼容 `speech_fix` 事件，含 `provenance="human"`、`channel="web"`、action。

章节 JSON 在请求内原子；章节 JSON 与 JSONL 事件跨文件不承诺事务，沿用现有 `speech fix` 顺序。静态 handler 必须将请求路径解析并限制在 `web_static` 根目录内；API path 不得落入 SPA fallback。

## 信息 UX

主区持续呈现全章繁中 `target` 阅读流，日文 `source` 是可展开辅助内容。稳定层级依序为：书籍/章节及进度 → 章节正文 → 段落/对话 → 行内说话人状态与操作 → 当前角色 evidence inspector → 待保存变更。无 attribution state 段是只读旁白：没有说话人槽、标旁白按钮、浮动首次指派入口或其他 mutation affordance。已有 attribution state 的对话行有状态、置信度、紧凑的角色名称下拉和 dirty 标记。未确认 `auto`/`unresolved` 行的右下角有 V/X 图标操作：V 只为已有非空自动候选生成本地 `confirm`，无候选的 unresolved V 禁用；X 生成本地 narration。confirmed/mixed 行不显示这两个快捷操作。行内控制采用满足 combobox 键盘契约的名称-only 选择器：可见 option 只显示角色 `target` 繁中名，活动候选仅让固定 inspector 进入“预览”态；用户明确确认后才写入本地 dirty operation，并由 inspector 显示为已选角色。服务端一律保存 canonical `source`。inspector 显示中文名、日文名/读音、aliases、性别文字标签/辅助色环、渐进展开的语体证据。table、grid、list 或 document feed 是实现选择；必须保持这组信息层级与无障碍语义。

章节加载后，焦点自动置于文档顺序第一条未确认说话人下拉；未确认条的 keyboard sequence 是 combobox → V → X → 下一未确认条，使用自然 DOM 顺序与明确 `tabIndex` 形成。disabled V 可见但原生不进入 Tab，顺序直接跳到 X。原文 `<summary>`、confirmed 和 mixed/state-free 段的行内控件不进入此快捷审校路径；confirmed combobox 保留鼠标更正但 `tabIndex=-1`，这是产品明确选择。mixed 没有任何 mutation control。未确认条不存在时不强制聚焦。

颜色仅传达审校状态，不得由角色 `gender` 派生：confirmed 与 unconfirmed 使用不同的、可读的边框/背景/文字状态 token；mixed/state-free 是中性。所有行的视觉状态从 `segments + dirty` 的有效审校视图派生：本地 `confirm/assign` 预览为 confirmed，`narration` 预览为 state-free；撤销恢复服务器快照。该投影不得修改 chapter 或提交 API。gender 只保留在 inspector 的文字证据，不影响段落、combobox 或 status chip。

筛选从不删除段落。默认 marker 为 `auto`/`unresolved`；激活筛选后 marker 是匹配且仍可审的交集。前后 marker 导航遵循 Meld 式逐条审阅，使用明确的“上一待审/下一待审”控制而非劫持行内 combobox 的方向键；已确认段不在默认 marker 队列，但可直接更正。置信度使用连续区间。高置信、非空预测项可全选生成本地 `confirm` operations，先在待保存变更摘要中审阅，再由唯一的“保存全部”提交；空 speaker 不可批量确认。

过滤仅改变高亮、前景/背景注意力层级；未命中正文仍满足正文对比度要求，marker 同时有状态文字/图标，不用颜色单独表达。性别粉/蓝仅为辅助，始终配文字标签、状态文本及满足对比度的焦点环。全部 UI 草稿由前端 dirty map 派生；每条 dirty operation 可撤销，尤其 narration 必须在保存前恢复原有 meta 视图。切章、离页、关闭前只在 dirty 非空时确认。保存条展示更改数、可展开的逐项变更摘要、错误和完成进度；`409` 保留草稿并提示用户刷新后重新审阅，绝不静默覆盖。

## 兼容与回滚

不修改 Document/Chapter/Segment schema，不增加新持久化键、DB 表或状态文件。前端和服务端共用既有 attribution metadata 键作为唯一可编辑性来源，不从引号、源语言或 UI 状态推断首次候选。移除 `speech web`、`speech_web.py`、前端静态资产和前端源码即可回滚；既有 `speech fix` 及 RunStore 数据保持可用。
