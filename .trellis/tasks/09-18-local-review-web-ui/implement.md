# 实施计划：本地说话人审校 Web UI

## 1. 前置与构建边界

- 新建 `frontend/` React/Vite/Tailwind 工程；配置 Vite 输出 `../trans_novel/web_static/`。
- 明确 `pnpm install && pnpm build` 为构建前提；不在 Python 命令内隐式执行 Node。
- 调整 Python 打包配置，使 `trans_novel/web_static/index.html` 和 assets 包含于 wheel。
- 验收：构建成功；wheel 内容包含入口 HTML。

## 2. 单书 Web 服务与只读投影

- 新建 `trans_novel/speech_web.py`，用标准库 HTTP handler 同源服务静态资产及 API。
- 在 `cli.py` 新增 `speech web <源文件>`，复用 `_runstore_for()`；豁免 API key 检查；仅 bind `127.0.0.1`，端口 `0`，成功 bind 后打开浏览器。
- 实现 book/chapter 投影：返回固定书籍、每章 `unconfirmed_count=auto+unresolved`、全章 segments、既有章节角色筛选结果、review 计数和 revision；角色选择注入无副作用 event sink，GET 不写入状态或 events。
- 验收：缺资产不监听且给出构建指引；GET 不能读写 chapter/events；请求非本书或非法章节失败。

## 3. 批量保存契约

- 实现 `speaker-batch` 的 JSON schema/类型检查、canonical roster/唯一 alias 规范化、attribution-state 与 mixed 限制和 revision 冲突响应。
- 在全书锁内重读、全量验证、内存应用、一次保存章节；成功后逐操作记录兼容事件。
- 实现 `confirm`、`assign`、`narration` 的既定 metadata 语义；无 `speaker/conf/status` 任一键的段拒绝全部 action，保持无关 meta 键。
- 验收：合法混合 batch 一次保存；任何非法 operation/无 attribution state 段/重复段/revision 冲突零写入零事件；已确认段可重指派。

## 4. 审校信息 UX

- 章节选择项显示 API 的 `unconfirmed_count`；章节加载后焦点进入第一个未确认 combobox，Tab 按段序串起未确认行的 combobox、V、X，跳过 disabled V；confirmed combobox 仅鼠标更正且不在 Tab，mixed 无 mutation control。实现固定书籍/章节与进度、完整 chapter surface、仅 attribution-state 段的行内繁中姓名 combobox、联动角色 inspector 和待保存变更；无 state 段只读且没有首次指派入口。不论 table/grid/list/feed 实现形态，均保持既定信息层级。活动候选只预览，确认选择才生成 dirty operation。
- 对 `auto`/`unresolved` 行实现右下角 V/X 图标按钮：V 仅为非空候选生成 `confirm` dirty operation，无候选时禁用；X 生成 narration dirty operation。confirmed/mixed 不显示。集中派生 `segments + dirty` 的有效审校视图，供 marker、筛选、combobox、快捷操作和状态 token 共用。用 status 而非 gender 设计 confirmed/unconfirmed 的不同颜色，并保持 mixed/state-free 中性。
- 实现角色资料渐进展示：中文名优先，日文/读音/别名辅助，性别仅辅助色环和文字；显示状态、置信度、dirty、保存错误与派生进度。
- 实现不隐藏正文且保持对比度的高亮筛选、显式 Meld 式 marker 前后导航、连续置信区间、默认未确认 marker、批量高置信确认及已确认修正。
- 前端只存易失 dirty operations；批量确认先进入可展开变更摘要，所有 operation（含 narration）可撤销；保存、丢弃、切章/离页确认及 `409` 保留草稿处理。
- 验收：所有筛选下 DOM 持续包含全章段落；操作仅在显式保存时发出 API；键盘与窄屏保持可用。

## 5. 测试与质量门

- Python：新增 `tests/test_speech_web.py` 覆盖 CLI、bind、资产缺失、安全静态路径、GET 无 events、每章 `unconfirmed_count`、操作语义（含 alias 规范化）、无 attribution state 的原子拒绝、revision 冲突、事件；保留 `test_speech_fix_cli.py` 和 `test_dialog_prefill.py` 回归。
- 前端：测试章节标签计数、章节加载后未确认 combobox 焦点/Tab 顺序、V/X dirty 语义与 disabled V、confirmed/mixed/state-free 无快捷操作、状态色不读取 gender；保留筛选高亮不隐藏且保持可读性、marker 顺序/显式导航、batch eligibility/变更摘要/撤销、候选预览不产生 dirty、确认选择后 inspector 联动、无 attribution state 段无 mutation affordance、dirty/保存和 409。
- 验收命令：

```bash
pnpm --dir frontend build
pnpm --dir frontend test
uv run pytest tests/test_speech_web.py tests/test_speech_fix_cli.py tests/test_dialog_prefill.py
uv run ruff check .
uv run pytest
```

## 风险与回滚点

- 每完成第 2、3、4 步先运行其局部测试；失败则在下一步前修复。
- 禁止把浏览器草稿写入 state 或新增 review 文件；禁止将 vendor API/state 模型移植。
- 可独立移除 Web 命令、服务、前端源码/资产以回滚；现有 speech 与 RunStore 文件格式不变。
