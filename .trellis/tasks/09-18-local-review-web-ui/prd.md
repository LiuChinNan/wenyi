# 本地小说审校 Web UI

## Goal

提供仅监听 localhost 的 TypeScript Web UI，包装现有 `uv run ./trans_novel speech` 工作流，使本地用户可按书籍与章节审阅对话、用 X-NER 列出的角色标注说话人，并将修改通过既有仓库函数写回 `./state/<book>/`。

## Confirmed Facts

- `vendor/github.ai.novel.inkos/` 仅可读：作为 TypeScript、服务端、Web UI 与 CSS 的参考来源，绝不写入或作为本功能的状态存储。
- 审校数据从 `./state/<book>/` 读取，保存仅写回该状态目录。
- UI 仅供本机使用，监听 localhost；不需要登录或多人协作。
- 修改必须写回 `./state/<book>/`，且复用既有仓库写入函数。
- 产品是现有 `uv run ./trans_novel speech` 命令的 Web 包装层。
- 新前端目录为 `./frontend`，使用 TypeScript。
- 日常入口为 `uv run trans-novel speech web <源文件>`：启动仅绑定 localhost 的服务并自动打开浏览器；源文件固定对应书籍，页面只展示该书及其章节。
- `frontend/` 使用 React、Vite 与 Tailwind；首次由用户显式运行 `pnpm install && pnpm build`，日常 `speech web` 仅服务已构建静态文件。
- 现有 `speech fix` 按单个章节或 `chapter/segment` 修改 `meta.speaker`、`meta.conf=1.0`、`meta.status="confirmed"`，并记录 `speech_fix` 人工事件；没有 HTTP 接口或清除标注操作。
- `RunStore` 提供带锁、原子化的章节读写；前端包装层必须经此契约写入。
- 自动归因会跳过 `confirmed` 和 `mixed` 对话；保存的人工标注应成为后续自动归因的锁定结果。
- 现有 CLI 不验证说话人是否属于角色表；Web UI 需将候选限定为章节角色。

## Requirements

- 页面展示由启动源文件固定的书籍，用户可选择该书章节。
- 章节下拉每个选项显示该章未确认对话数，定义为 `status` 为 `auto` 或 `unresolved` 的段数；不得以 manifest 完成状态替代。
- 所选章节展示 X-NER 识别出的角色。
- 所选章节展示完整正文；仅已有 attribution state 的段可将说话人标注为该章节角色之一。
- 用户可按状态、说话人、未保存改动、对话/旁白、置信度区间及繁中全文搜索筛选审校关注项。
- 筛选不得隐藏章节正文或破坏完整上下文：所有段落必须持续显示；匹配项以调整前景/背景色突出，未匹配项保留正常可读性。
- 无筛选时，所有 `auto` 或 `unresolved` 对话必须作为待审标记突出；用户可像 Meld 的差异审阅一样在待审标记间逐条前进或后退。`mixed` 可显示/筛选，但首版不进入默认待审队列。
- 置信度筛选采用连续区间；匹配段成为待审标记而非隐藏/抽取列表。
- 用户可对筛选命中的多个对话执行批量操作，并在保存前审阅其待提交改动。
- 对置信度区间筛选命中且已有非空预测说话人的对话，用户可全选并批量标记为 `confirmed`；`speaker=null` 的未解析项不得批量确认，保留逐条审阅。
- 已确认对话默认不属于待审导航，但用户可直接选择并更正其说话人；保存后仍为 `confirmed`。
- 章节审校完成由现有状态派生：当前快照不存在 `auto` 或 `unresolved` 段落即完成；不得增加独立完成状态。
- 说话人改动只在用户显式触发“保存全部”后写入状态；页面不得自动暂存或自动落盘。
- 用户可将段落标记为非对话/旁白；保存时删除该段 `meta.speaker`、`meta.conf`、`meta.status`。此为当前快照清除操作，不是永久人工锁；日后重新运行自动归因可再次判为对话。
- attribution state 指段落 `meta` 含任一 `speaker`、`conf` 或 `status` 键；包括 `speaker=null, status="unresolved"` 的待定对话。没有 attribution state 的段落是只读旁白：不得显示说话人下拉、标旁白或首次添加说话人的浮动操作。
- 前端可见性不是权限边界。批量保存 API 对没有 attribution state 的段拒绝 `confirm`、`assign` 与 `narration`，保持零写入、零事件。
- 本任务不扩展自动归因的引号/语言候选规则；候选资格只由既有 state 决定。`dialog_attribution._is_candidate()` 当前仅处理日文源文，属既有管线行为。
- 用户无需阅读日文：页面必须以完整章节的繁体中文草稿译文提供上下文；日文原文仅作辅助信息。
- 审校主视图采用适合字幕/翻译编辑的逐段阅读形式；首版只可改说话人，不可编辑正文译文。
- 角色与说话人信息采用群组化视觉呈现；性别可作为辅助色彩线索（女粉、男蓝），但不得成为唯一识别方式。
- 每条对话行内嵌仅显示角色名称的下拉选择器；选中或聚焦角色后，固定角色信息侧栏联动显示其完整识别信息，供判断但不挤占正文阅读。
- 页面必须以一致的信息层级组织内容：书籍/章节与审校进度、章节正文、段落/对话、说话人状态与操作、角色证据、待保存变更各有稳定且可辨识的语义层级。具体使用 table、grid、list 或 document feed 不作产品约束。
- 行内角色下拉的可见选项必须以角色 `target` 繁中名呈现，服务端保存 canonical `source`；候选移动只预览侧栏，不得在用户确认选择前产生脏改动。
- 成功切换章节后，焦点落在文档顺序第一个未确认（`auto` 或 `unresolved`）说话人下拉；随后 Tab 顺序按段序经过每条未确认对话的下拉、V、X，不包含 confirmed/mixed/state-free 段的操作。confirmed 说话人下拉保留鼠标更正，但不进入 Tab；原文展开也不进入此快捷序列。若该章没有未确认对话，则不强制转移焦点。
- 每条未确认对话在行右下角有图标按钮：V 将已有非空自动候选加入本地 `confirm` 改动；X 将该段加入本地 `narration` 改动。`unresolved` 无自动候选时 V 保持可见但禁用，并说明原因；二者均不直接写 state。
- 视觉颜色只表达审校状态，绝不表达角色性别：confirmed 与 unconfirmed 使用不同前景/背景/边框状态色；角色 gender 不得影响段落、说话人下拉或状态 chip 的颜色。`mixed` 与 state-free 段保持非审校中性外观。
- 批量确认必须先生成本地待保存改动和变更摘要，不能直接写 state；用户可在保存前撤销任一改动，包括标旁白。
- UI 采用适配高密度人工审校任务的现代 Web/UX 模式；具体交互需在调研及需求确认后决定。
- 不引入远程服务、认证或协作状态。

## Acceptance Criteria

- [ ] 本机可启动 Web UI，且仅绑定 localhost。
- [ ] `uv run trans-novel speech web <源文件>` 可启动服务并打开对应本机页面。
- [ ] 已构建前端静态文件缺失时，启动命令给出明确的 `pnpm install && pnpm build` 指引，且不隐式执行 Node 构建。
- [ ] 用户可确认由启动源文件确定的书籍，并从该书选择章节。
- [ ] 章节下拉显示每章 `auto + unresolved` 未确认对话数，数值与对应章节 API `review_counts` 一致。
- [ ] UI 可显示章节 X-NER 角色及其全部对话。
- [ ] 用户仅可为已有 attribution state 的段选择或修改说话人标注，候选仅为该章节角色，或标为非对话/旁白；无 attribution state 的段没有相关操作。
- [ ] 用户可使用已确认的筛选条件过滤对话。
- [ ] 应用筛选后，章节所有段落仍完整可见；仅匹配项的前景/背景视觉状态改变。
- [ ] 无筛选时，可在全部未确认对话间逐条导航；筛选后，导航仅遍历匹配的待审标记但不隐藏其他正文。
- [ ] 用户可全选高置信、非空预测说话人的筛选结果，批量形成确认改动；空说话人项不在该操作中确认。
- [ ] 已确认对话默认不出现在待审导航中，但可被手动更正并作为 `confirmed` 保存。
- [ ] 页面显示由现有段落状态派生的章节审校进度；当前不存在 `auto` 或 `unresolved` 段落时显示完成。
- [ ] 未保存改动清晰可见；仅点击“保存全部”才写入状态。
- [ ] 用户可在不阅读日文的前提下，通过全章繁体中文译文与相邻上下文完成说话人审核。
- [ ] 每条对话可通过行内名称下拉框指派说话人；固定侧栏随选中角色展示其可用于判断的完整资料。
- [ ] 行内角色列表只显示繁中角色名；移动候选仅更新侧栏预览，明确确认选择后才将该行加入未保存改动。
- [ ] 章节加载完成后首个未确认说话人下拉获得焦点；Tab 以段序遍历未确认对话的下拉、V、X，confirmed/mixed/state-free 段不进入此审校快捷序列；confirmed 下拉只可鼠标更正。
- [ ] 未确认对话有右下角 V/X 图标按钮：V 仅确认非空自动候选，未解析无候选时禁用；X 形成可撤销的旁白改动；两者均仅在“保存全部”后写入。
- [ ] confirmed 与 unconfirmed 审校状态有可辨识的不同颜色，且任何角色 gender 值不改变段落、下拉或状态 chip 的前景/背景色。
- [ ] 批量确认只生成本地待保存改动；变更摘要可查看、逐项或全部撤销，且“标旁白”在保存前可恢复为原状。
- [ ] 筛选造成的非匹配降强调不低于正文可读性对比要求，marker 还须有非色彩标记。
- [ ] 书籍/章节与审校进度、正文、段落、说话人操作、角色证据和待保存变更在桌面与窄屏都有一致、可辨识的层级与标题/标签。
- [ ] 非对话/旁白保存时删除 `meta.speaker`、`meta.conf`、`meta.status`，不引入新的人工锁定状态。
- [ ] `speaker-batch` 拒绝针对无 attribution state 段的 `confirm`、`assign`、`narration`；该请求不写章节也不追加事件。
- [ ] 保存后，修改可由现有仓库函数写回 `./state/<book>/`，不写入 vendor 目录。

## Out of Scope

- 登录、权限、多人协作、远程部署。
- 对 `vendor/github.ai.novel.inkos/` 的写入。

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
