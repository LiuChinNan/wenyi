# 信息 UX/UI 对抗性审查

## Verdict

**GO，条件是把界面固化为一致的章节审校信息层级。** [INFERRED, HIGH] 用户需要从繁中章节上下文和角色证据判断说话人；行内控件只是落点，不能成为阅读主角。

## 第一性原理与 Clean Target（geju）

| 真正问题 | 必须保留 | 必须拒绝 |
| --- | --- | --- |
| 不读日文的读者如何连续判断说话人？ | 全章 `target` 阅读流、相邻上下文、角色证据 inspector。 | 只列“问题对话”的表格、按筛选隐藏正文。 |
| 如何快速通过已可信项并集中判断不可信项？ | `auto`/`unresolved` marker、连续置信区间、Meld 式前后导航、批量确认。 | 每行常驻复选框和多选表格，导致审校阅读退化成录入。 |
| 如何避免错误或丢失？ | 易失 dirty map、变更摘要、撤销、一次显式保存、409 保留草稿。 | 自动保存、服务端草稿、静默覆盖。 |

**Clean target**：中央区是章节阅读面；marker 是叠加的审校轨；行内 selector 是最小决策控制；侧栏是当前候选或已选角色的证据面；底栏是唯一提交面。这个结构让“读 → 看证据 → 指派 → 继续”持续成立。[DESIGN, HIGH]

## 证据

- 段的 `source`、`target`、`meta.speaker/conf/status` 可形成全部审校信息，且邻近上下文来自已排序 segments。`dialogue-review-ux-and-batch-state.md:13-19,36-38`。[KNOWN]
- 角色可用 `source/target/aliases/reading/gender/pragmatics` 消歧；长描述不适合塞入 option。`dialogue-review-ux-and-batch-state.md:45-53`。[KNOWN/INFERRED]
- WAI combobox 要求受限选项、焦点/选择分离及键盘语义；interactive grid 与可编辑 cell 会引入独立的方向键模式。`dialogue-review-ux-and-batch-state.md:29-31,45-47`。[KNOWN]
- 全部段落可持续显示是已批准 PRD 约束；`auto`/`unresolved` 是真实状态，`mixed` 为归因锁。`prd.md:28-30`；`dialog_attribution.py:342,358-363,487-500`。[KNOWN]

## 对抗性发现

| 优先级 | 发现 | 实际误用路径 | 修正 |
| --- | --- | --- | --- |
| P0 | 原设计把“focus 或选择”都视为指派，但没有区分浏览候选与提交选择。 | 用户浏览名称以看侧栏资料，却意外把多行变成 dirty。 | 名称-only combobox 的活动候选仅预览 inspector；明确确认才写 dirty operation。 |
| P0 | narration 清掉行内槽后没有撤销路径。 | 用户误标旁白，只能重载并丢弃全章草稿。 | dirty summary 保留原始值；每项可撤销/恢复，保存前绝不写 state。 |
| P1 | 批量确认只有“全选”概念，没有认知边界。 | 用户把当前筛选视为持久化，误以为已保存，或在正文中被复选框淹没。 | 工具条批量动作只生成本地 operations；底栏摘要明确 `N` 项、可展开/撤销，唯一保存点不变。 |
| P1 | “降饱和但可读”缺少可验证阈值。 | 筛选后用户无法读未命中的上下文，违反完整上下文目标。 | 未命中正文仍满足正常文本对比；marker 除色彩外有文字/图标/outline。 |
| P1 | 箭头导航和行内可编辑控件会争抢键盘。 | 用户想在 combobox 浏览名称却跳到其他对话。 | 不使用 ARIA grid；document feed 保持原生 tab/combobox 行为，marker 用显式前后控制。 |

## Keep / Cut / Defer（hai-razor）

| 概念 | 结论 | 原因 |
| --- | --- | --- |
| 全章连续阅读面 | Keep | 删除后直接失去说话人判断上下文。 |
| 行内名称-only selector | Keep | 是每条归因的最短行动路径；详细资料转移给 inspector。 |
| 联动 inspector | Keep | 移除后不读日文的用户失去已有角色语用证据。 |
| ARIA grid / spreadsheet layout | **DEPRECATED** | 原审查建议不采用该形态；用户已明确 table/grid/list/feed 不是产品决策。替代约束：任一实现必须保持书籍/章节、正文、段落、操作、证据、待保存变更的语义层级与一致性。 |
| 每行多选 checkbox | Delete | 批量范围已由 filter/marker 定义，常驻 checkbox 不增加判断信息。 |
| 服务端草稿/审校进度状态 | Delete | 用户明确 no auto draft；已有 meta 可派生进度。 |
| 主题、跨书工作台、复杂 diff 可视化 | Defer | 不证明当前说话人判断闭环；首片不能消费此复杂度。 |

## 落地审查（goudi）

**最小视觉/交互 proof**：fixture 章节渲染为完整繁中阅读流；激活 `conf > 0.9` 只高亮目标、未命中段仍可读；活动角色候选改变 inspector 但不变 dirty；确认一个候选后才出现 dirty；批量确认产生可撤销摘要；保存后重载显示 confirmed。

**Falsifier**：若用户必须离开全文上下文才能看角色证据、浏览候选会产生未预期改动、或筛选使非命中文本不可读，此信息架构失败，应暂停动画/主题等视觉扩展并回到阅读面。

## Standards vs Spec 预审（code-review）

**Standards**：对话列表不应假装成 ARIA grid；combobox、focus visibility、文本对比和错误摘要须以任务已有 WAI/WCAG/GOV.UK 资料验证。尚无实现 diff，不能进行 hunk 级 code review。

**Spec**：修正后设计覆盖全章不隐藏、繁中优先、名称-only 行内指派、侧栏证据、marker 工作流、连续置信筛选、批量确认、撤销、显式保存和本地草稿。实现阶段须以本报告 proof/falsifier 转为前端验收测试。
