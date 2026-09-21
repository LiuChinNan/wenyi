# 术语审校 Grid：架构审查（Oracle）

## 结论

推荐语义拆分，但收紧为：`TermReviewWorkbench` 持有纯视图状态；`useGlossaryReview` 持有 glossary 的唯一可写状态和并发门禁；Grid 与 Action 都不能自建草稿或 revision。`TermToolPanel` 承担全局保存/撤销/刷新；`TermActionPanel` 只服务当前 `source` 的采纳、NLP fix、refine。现有 `TermActionPanel` 同时装全局保存和当前词动作，造成职责混杂。 [KNOWN · HIGH；`TermActionPanel.tsx:30-105`]

## 状态所有权

| 状态/行为 | 唯一 owner | 消费者 | 规则 |
|---|---|---|---|
| `terms`、服务端 `filters`、`dirty` 合并、`glossaryRevision`、`saving`、`stale`、全局错误 | `useGlossaryReview` | Workbench 全部区域 | Hook 是唯一读写/API 一致性边界；按 `source` 合并草稿已存在。 [KNOWN · HIGH；`useGlossaryReview.ts:23-76`]
| `selectedSource` | `TermReviewWorkbench`（可由 `App` 保持，不能下沉 hook） | Grid、Action、Toolbar 的“下一处草稿” | source 是身份；排序不改变它。筛选移走该 source 时清空选择并令 Action 进入空态；排序后仍可见则保留。 [KNOWN + INFERRED · HIGH；当前 `selectedTerm` 在 `App.tsx:45-102`]
| `sort={field,direction}` | `TermReviewWorkbench` | ToolPanel、Grid | 纯客户端视图派生；二级固定 `source`。不可写入 hook/API，不可按 row index 保存。 [KNOWN + INFERRED · HIGH；`fetchGlossary` 无排序参数，`api.ts:69-75`]
| effective row | Workbench 派生函数 | Grid、Action | `serverRow + dirty[source]` 一次计算；Grid 不保存字段副本。编辑只调用 `addDirty({term: source, ...})`。 [KNOWN + INFERRED · HIGH；现有 dirty 已按 term 合并，`useGlossaryReview.ts:54-76`]
| Grid 焦点、局部 scroll anchor | `EditableTermGrid` | 无 | 仅 UI 临时状态；以 source 复位/定位，绝不泄漏为全局业务状态。 [INFERRED · HIGH]
| occurrence 列表、加载/应用结果、occurrence selection | `NlpFixAction` | `OccurrenceGrid` 受控展示 | selection key 为 `source + occurrence.index`，切 source 必清空；不能与 Grid 选行共用 Set。 [KNOWN + INFERRED · HIGH；现有 `GrepScroller` 切 term 清 selection，`GrepScroller.tsx:33-45`]
| refine proposal、research/apply 状态、conflicts | `GlossaryRefineAction` | 自身 | proposal 随 source 或 revision 失效；不能自动写进 dirty。 [KNOWN · HIGH；`RefineChat.tsx:24-37,59-72`]
| revision/stale mutation gate | Hook owns truth；Workbench/Action 只消费 `mutationBlocked = stale || saving` | ToolPanel、NLP、refine、adopt | 所有 revision 写请求统一禁用；任一路径遇 409 必通知 Hook 置 stale、保留 dirty、停止其他写入。现有 hook 只在 adopt/save 处理 409，Action 未使用 `stale` 门禁。 [KNOWN · HIGH；`useGlossaryReview.ts:85-145`、`TermActionPanel.tsx:57-71`]

### 边界与传参

允许 Workbench 向 Grid/Action 传 `selectedSource`、effective row、revision、gate 与事件；这是同一页面的显式控制面，不是 prop-drilling。禁止把 `dirty`、`terms`、`saveAll` 原样层层穿入 `NlpFixAction`/`OccurrenceGrid`：Action 仅接当前 effective fix fields 和 mutation callbacks。API 调用可暂留 Nlp/refine 子组件，**但**所有 `ApiError(409)` 必须回报 Hook；更干净方案是由 hook 暴露受门禁保护的 mutation commands。后端/API 不应承担排序、表格焦点或草稿合并。 [INFERRED · HIGH]

## 对抗性发现

| # | 发现 | 严重度 | 最便宜 guard |
|---|---|---|---|
| 1 | 1000 行 × 多个受控 input/select 尚无实测证据；现有单卡已是受控输入。直接引入虚拟化会同时增加编辑、sticky、焦点和 scroll-to-source 复杂度。 [KNOWN + GUESS · MED；`TermCard.tsx:75-167`] | M | 先用真实 1000 行和长 CJK 值量测首次渲染、滚动、连续输入；不达预算再选稳定 source-key 虚拟化。首版不预置虚拟化。 |
| 2 | dirty 当前是按 `term` 合并，且 `prev` 是首次编辑快照；若 Grid 用排序 index 当 key 或本地行副本，排序/刷新会把编辑写到错误行。现有 `TermFocus` 本身按可见数组 index 导航。 [KNOWN · HIGH；`useGlossaryReview.ts:54-76`、`App.tsx:69-102`] | H | 所有 row key、selection、dirty lookup、scroll target 一律 `source`；排序只重排派生 rows。测试“编辑→按 type/gender 排序→保存”保持同一 source patch。 |
| 3 | 用户要求 occurrence target 列，但真实 `OccurrenceRow` 只有 `surface`/`snippet`；前端没有可推导目标文的契约。 [KNOWN · HIGH；`types.ts:176-184`、`api.ts:97-102`] | H | 首期显式 `target unavailable`，不伪造译文。要显示 source+target，先扩 API 返回 `source_*`、`target_*` 和缺失语义，再更新类型与 UI。 |
| 4 | `NlpFixRow` 有 `no_db`，但现 UI 未传它；它没有 `reading`、`note`。把“更多字段”直接复制自 Glossary/Refine 会产生无效或静默丢失输入。 [KNOWN · HIGH；`types.ts:193-206`、`GrepScroller.tsx:65-78`] | H | 首版仅暴露 NlpFixRow 已有字段；`no_db` 先取得产品语义/值域/权限契约才显示；reading/note 不进 Nlp Fix。 |
| 5 | 409 stale 已可在 save/adopt 中保留 dirty，但 Action 的 nlp-fix/refine 仍能以旧 revision 写入，因为 `stale` 仅显示在 panel，未用于 disabled，也未处理其 409。 [KNOWN · HIGH；`useGlossaryReview.ts:97-103,136-144`、`TermActionPanel.tsx:57-100`、`GrepScroller.tsx:59-87`] | H | 单一 `mutationBlocked` 传所有写按钮；子 action 捕获 `ApiError(409)` 调 Hook `markStale`，保留草稿和明确 refresh。refresh 后不自动应用旧 proposal/选集。 |
| 6 | 当前 aside 已 `overflow-y-auto`，其内 Grep 又 `overflow-y-auto`；设计若再把 refine 变滚动区，三层会抢 wheel/focus。此嵌套事实已存在。 [KNOWN · HIGH；`TermActionPanel.tsx:52-54`、`GrepScroller.tsx:110-127`] | M | grid、occurrence、refine 为同级定高 pane；每 pane 至多一个纵滚。窄高切 Action tabs，不在滚动 pane 内嵌另一个列表 scroller。 |
| 7 | 当前全局键盘仅拦 Left/Right 且跳过输入。Grid 若把 Up/Down/Enter 绑定到 window 或 row index，会吞 select/input 原生行为，或排序后焦点落错行。实际新键盘模型尚未实现。 [KNOWN + GUESS · MED；`TermFocus.tsx:15-54`] | M | 不做完整 ARIA grid；原生 table + 原生输入 Tab 流。只在非输入 row 容器处理方向键，按 source 定位；量测/手测焦点规则后再扩展快捷键。 |

## 分阶段落地判定（geju → goudi）

**Go，但只做 grid-first。** 目标不是“完整术语工作台”，而是证明 1000 词能按列扫描、就地改动、按 source 保存，且排序不损坏草稿。

1. **Phase 1：Grid vertical slice。** ToolPanel 的排序/全局 save/refresh；30vh `EditableTermGrid`；source 选行；effective dirty overlay；保留现有 Action 语义与 API。实测 1000 行：连续改 20 条、三种排序、定位草稿、保存后 source/dirty/revision 正确。
2. **Phase 2：OccurrenceGrid。** 25–30vh HV scroller、当前结果全选/取消全选、计数一致。target 仅在后端契约完成后显示真实数据。
3. **Phase 3：布局收口。** refine 与 NLP 作为独立 action panes；仅因已测得可用高度不足才切 tabs。不要重写 refine research/confirm 语义。

**明确不做：**服务端排序、整表粘贴/多术语批改、列拖拽/持久化、完整 ARIA grid、前端拼造 occurrence target、逐字段三方冲突合并、自动采纳 refine proposal。

**停止规则：**若真实 1000 行下 source-key 不能保持编辑与焦点正确，或量测显示 30vh Grid 的输入/滚动不可接受，停止 Phase 2/3；先验证可编辑虚拟化。若虚拟化不能保持原生输入焦点和 source 身份，缩回分页/窗口化设计，不上线错误行编辑。 [INFERRED · HIGH]

## 必须先冻结的契约

1. **Occurrence target：**`OccurrenceRow` 缺 target/source context；先定 API 字段与“无 target”语义。 [KNOWN · HIGH]
2. **NLP fix 字段：**`no_db` 已有类型但缺产品语义；`reading`、`note` 不在 `NlpFixRow`，不得纳入 UI。 [KNOWN · HIGH]
3. **排序范围：**当前 GET 仅 `status/search`，无 sort；首期定义为“当前服务端返回集 + 本地 verdict 过滤”的客户端排序。若产品要求全库排序，另开后端分页/sort 契约，不偷塞参数。 [KNOWN · HIGH；`useGlossaryReview.ts:32-48`、`api.ts:69-75`]
