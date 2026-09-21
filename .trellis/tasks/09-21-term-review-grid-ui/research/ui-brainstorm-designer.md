# 术语审校 Grid UI：设计研究

## 结论

**推荐：桌面端采用“工具条 → 可编辑审校表 → 挂接行动区”的单页工作台；行动区内是上下分割的 nlp-fix 命中表与 refine 区。** [INFERRED · HIGH]

审校者每分钟不是逐张阅读术语卡，而是：**扫一批同类行 → 就地判断/改字段 → 选中若干命中 → 批量应用或发起研议 → 继续扫下一批**。1000 词任务核心是表格可见密度、稳定选择和批量行动；`TermFocus` 的前/当前/后卡片流不服务此循环，应退出主入口。现有代码也显示它以全局左右键和单词选中为中心，而 `GrepScroller`、`RefineChat` 依赖该单选状态。[KNOWN · HIGH；`TermFocus.tsx:24-62`、`GrepScroller.tsx:8-25`、`RefineChat.tsx:9-13`]

## 格局判断（geju）

### 被继承约束

- 将“选中术语”误当作“审校主界面”，导致一词一卡、横向前后导航、右栏行动面板。此为现有内部组件形状，不是已知用户/API/数据契约。[KNOWN · HIGH；`App.tsx:559-583`]
- 一行术语的字段被卡片排版拆散，令视觉面积随字段数膨胀；1000 行时无法比较同列差异。[KNOWN · HIGH；`TermCard.tsx:75-182`]

### 干净目标（假设）

“术语审校”是一个**以 source 为稳定行键、以草稿覆盖值渲染、以当前行驱动下方行动区的表格工作台**，不是卡片浏览器。保留术语的 staged dirty/save 与 revision 契约；删除卡片式导航作为主流程。 [INFERRED · HIGH]

| 动作 | 目标 |
|---|---|
| 删除 | 主入口的 prev/current/next 卡片、swipe、上一词/下一词/首末导航。 |
| 合并 | `TermToolbar` 的检索、筛选、排序、dirty 计数与批量保存状态，成为单一 workbench 工具条。 |
| 拆分 | 编辑表只负责行编辑/选择；行动区只负责 nlp-fix 和 refine。不能把 occurrence 选集混入术语表选择。 |
| 保留 | `source` 选中、按 source 合并 dirty、保存前类型校验、409 留草稿、nlp-fix/refine 的显式应用。 [KNOWN · HIGH；`useGlossaryReview.ts:54-76,108-145`]

**高格局取舍：**优先冻结 `source` 列，不冻结所有编辑列；编辑字段需要横向滚动。冻结过多列会把 CJK 译法与输入控件挤成不可读碎片。[INFERRED · MED]

## 语义部件图

```text
TermReviewWorkbench
├─ TermToolPanel                 筛选、排序、进度、dirty/save、刷新
├─ EditableTermGrid              术语表；当前行 → selectedTerm
└─ TermActionPanel (attached)    始终服务 selectedTerm，不单独导航
   ├─ NlpFixAction
   │  ├─ FixFieldSummary          当前行的有效编辑值 + 可提交字段范围
   │  └─ OccurrenceGrid           选集、source/target、批量 apply
   └─ GlossaryRefineAction        research → proposal → explicit confirm；冲突只读
```

“attached”表示行动区的上下文来自表格当前行；不表示它与表格共享滚动容器或复选选择集。[INFERRED · HIGH]

## 每个部件：最佳实践

### 1. TermToolPanel（术语工具条）

**职责。** 搜索、status/verdict 筛选、排序（source/type/gender）、结果数、当前行、dirty 数、保存/撤销全部/刷新。排序状态应显式显示“字段 + 升/降”，不能隐藏在一次点击的无标签图标中。[INFERRED · HIGH]

- **密度：**一行主控件：搜索、筛选、排序、`已显示 n / 总 n`；保存状态固定靠右。低频筛选可收起，但排序不可收起，因为它是 1000 行扫描工具。现有工具条已有搜索和筛选，适合演进。[KNOWN · HIGH；`TermToolbar.tsx:32-109`]
- **键盘与焦点：**`/` 聚焦搜索（输入框内不劫持）；`Esc` 清搜索/关闭打开菜单；排序按钮为原生 button，`aria-pressed`/可见文字说明方向。保存完成后焦点留在触发按钮；刷新或 409 不抢走当前编辑格焦点。[COMMON · HIGH]
- **状态：**加载时保留工具条、显示表格骨架行；空筛选显示“无匹配术语”与清除筛选按钮；加载错误显示可操作的重试，不以空表伪装失败。现有 hook 仅暴露 error，设计落地需区分初载/刷新 loading。[KNOWN + INFERRED · HIGH；`useGlossaryReview.ts:23-48`]
- **不做：**不再提供前/后/首/末按钮；“下一处改动”改为“定位下一条草稿”，滚动并激活对应表格行即可。[INFERRED · HIGH]

### 2. EditableTermGrid（可编辑术语表）

**职责。** 让用户按列扫描并在单元格内修改。使用原生 `<table>` 语义而非伪 ARIA grid；只有在完整实现 ARIA grid 的行/列键盘模型时才可升级。输入控件本身已具备可靠 Tab 流。[COMMON · HIGH]

| 列组 | 建议列 | 行为 |
|---|---|---|
| 固定识别 | source、dirty 标记 | `source` sticky-left；单击非输入区域选中此行；长词两行截断 + hover/focus 显示全文。 |
| 高速编辑 | target、type、subtype、gender | 最靠左的可编辑组；target 宽度下限约 12–16 CJK 字；type/gender 使用紧凑 select。 |
| nlp-fix 扩展输入 | extra、alias_to、canonical、keep（只读/当前值）、`no_db`（若确认后端语义） | 与当前 `NlpFixRow` 支持字段对齐；不要把 reading/note 放入 fix UI，当前请求契约不接受它们。 [KNOWN · HIGH；`NlpFixRow` 仅含这些字段，`types.ts:193-206`] |
| 审校证据 | verdict、reason、status、aliases、note、first_chapter/provenance | 默认显示紧凑判定/状态；其余列可横滚后查看，避免主扫描区变宽。 |

- **排序：**source/type/gender 三列点击切换 asc/desc；排序作用于筛选后的客户端可见集，保留当前 source 选中而非使用排序后的数字位置。`type`、`gender` 空值要稳定地归后，二级排序固定 source，避免编辑后行无规律跳动。[INFERRED · HIGH]
- **编辑：**行显示“草稿”底色/小圆点，单元格不显示大量边框；失焦即合并到该 source 的 dirty op，保存仍由工具条批量触发。编辑不自动提交、更不自动触发 nlp-fix/refine。[KNOWN + INFERRED · HIGH；dirty 现为 per-term merge，`useGlossaryReview.ts:54-76`]
- **焦点与键盘：**Tab/Shift+Tab 在原生控件间移动；`Enter` 在非编辑单元格时选择当前行并把焦点交给 target；按 Up/Down 仅当焦点位于表格的非输入行容器时选择相邻行，绝不吞掉 select/input 的方向键。选行后的 scroll-into-view 必须只滚动表格自己的纵轴。[COMMON + INFERRED · HIGH]
- **固定与滚动：**单一 grid scroller 同时拥有 `overflow-x:auto` 与 `overflow-y:auto`；thead sticky-top，source sticky-left，二者交叉单元格最高层级/不透明背景。表头、首列和数据行在同一个滚动容器，避免双表头错位。[COMMON · HIGH]
- **虚拟化：**首版以 1000 行实际测量为准；超过 **200 可见/已过滤行**或实测 scroll/input 延迟即虚拟化。虚拟化必须支持稳定 source key、可编辑受控输入、sticky header、滚到 selected source；不能以 row index 当 key。1000 行虽可初始渲染，但每行多个受控输入与 select，200 是保守性能阈值而非猜测的失败断言。[INFERRED · MED]
- **行高与 CJK：**默认单行 40–44px；reason/note/snippet 不在主行无限换行。对长 CJK 值用省略/双行截断，焦点时浮层或行详情显示完整文本；永不为一个长 note 把全表行高撑开。[COMMON · HIGH]
- **空/加载/错：**table 保留 header；tbody 内显示 full-span loading、empty 或 error 行。无 selected row 时行动区为引导态。[INFERRED · HIGH]

### 3. NlpFixAction / OccurrenceGrid（命中选集与应用）

**职责。** 对当前 source 的命中逐条选择，并将当前行的有效 staged 值批量送入 nlp-fix；它不是另一个术语编辑器。

- **表列：**选择框、`ch:seg:occ`、source text（surface + source snippet）、target text（target/snippet；不可用时明确 `—`）、状态/结果。当前 `OccurrenceRow` 只有 `surface` 和 `snippet`，没有 target；“译文列”是待确认/扩展的 API 契约，不能在 UI 中假装已有值。[KNOWN · HIGH；`types.ts:176-190`]
- **批量按钮：**`全选当前结果（n）`、`取消全选`、主按钮 `应用到已选（n）`。全选只影响当前筛选/当前请求结果，按钮文字说明范围；不可跨术语保留选集。现有实现仅有单个 apply，且 term 改变会清选，后者应保留。[KNOWN · HIGH；`GrepScroller.tsx:33-45,59-87,128-143`]
- **“更多 nlp-fix 输入字段”：**在 action 标题下展示本次会写入的字段摘要，且允许打开“本次覆盖字段”编辑条，只暴露现有 `NlpFixRow` 允许的 `target/type/subtype/gender/extra/alias_to/canonical/keep`；`no_db` 仅在产品确认语义和权限后加入。这个编辑条产生当前 source dirty，不直接绕过保存模型。`reading`、`note` 暂不纳入，因为当前 NlpFixRow 没有这些字段。[KNOWN + INFERRED · HIGH]
- **滚动：**自身为一个 HV scroller，sticky header；列宽最小化后横滚。source/target 可各占较宽列，禁止为适配窄面板压成字符竖排。occurrence 内不再嵌套另一个可滚动 snippet 区。[COMMON · HIGH]
- **键盘/焦点：**checkbox 原生 Tab；表头 checkbox/按钮可达；应用成功焦点回到 apply 按钮、播报已应用/跳过/冲突计数的 live status。切换 term 时若已有未应用选择，先明确丢弃选集；不静默带到新 term。[COMMON + KNOWN · HIGH]
- **状态：**loading skeleton、零命中、请求错误+重试、应用中禁用选择和 apply、结果摘要保留到下次 term 改变。现有 `GrepScroller` 已有 error/zero/applying 的基本状态。[KNOWN · HIGH]

### 4. GlossaryRefineAction（术语研议）

**职责。** 为当前词发起研究，审阅结构化建议后显式应用；冲突只读，不与 nlp-fix 的多选混用。

- **密度：**默认是紧凑空态 + “发起研究”；只在研究返回 proposal 时展开提案。提案字段用两列定义表，长 rationale/note 纵向展开，避免行动区初始高度被撑满。[KNOWN + INFERRED · HIGH；`RefineChat.tsx:95-151`]
- **焦点：**点击研究后焦点停在按钮并公布“研究中”；proposal 出现后将焦点移动到 proposal 标题（不直接跳到确认，以防误应用）；confirm 需要明确文案“确认应用提案”。[COMMON · HIGH]
- **冲突：**显示未裁决数量和只读列表；移动端或垂直空间不足时折叠已裁决项。现有接口/组件已把冲突与 proposal 分开，保留此边界。[KNOWN · HIGH；`RefineChat.tsx:154-170`]
- **状态：**术语变更/新版 revision 时废弃旧 proposal；research error 与 apply error 分别可重试；no_suggestion 是正常空结果，不能使用错误红色。[KNOWN + INFERRED · HIGH；`RefineChat.tsx:24-37,39-72`]

## 页面空间与滚动规则

### 桌面（推荐工作台）

页面根容器为受控高度工作台（浏览器可用高度扣除全局 header 与安全边距），不是全页面连续内容流：

| 区域 | 高度预算 | 说明 |
|---|---:|---|
| 工具条 + 全局状态 | 内容高，约 8–12% | sticky 于页面根或工作台顶部；只此一个全局 sticky。 |
| EditableTermGrid | **≤ 30vh** | 推荐 28–30vh；独立 HV scroller。 |
| OccurrenceGrid | **25–30vh** | 推荐 27vh；独立 HV scroller。 |
| RefineAction | 剩余空间，建议至少 20vh | 自身内容纵滚；不反过来挤压前两张表。 |

当可用高度太小（例如小笔电横屏）时，行动区切换为 tab：`NLP Fix (n)` / `研议`，一次只显示一项；term grid 和 occurrence grid 仍保持各自预算。这个切换是空间策略，不改变数据状态。[INFERRED · HIGH]

**滚动不变量：**页面最多一个外层恢复/导航滚动；每个可扫描数据表各一个独立 HV scroller；任一 scroller 内不得再放能捕获滚轮的纵向 scroller。wheel 到达表格边缘时允许事件交给外层，不能制造“滚不动”的滚动陷阱。[COMMON · HIGH]

### 移动端

不压缩三块桌面工作台。工具条保留，术语表变为全屏/主视图的横滚表；选中行后通过底部 sheet 或二级标签进入 `NLP Fix`、`研议`。移动端不提供 hover 才可见信息，长文本通过点击行详情显示。表格与行动区不能同时争夺一屏的两个纵向滚动面。[INFERRED · HIGH]

## 方案比较

| 方案 | 结构 | 优点 | 代价/失败模式 | 判断 |
|---|---|---|---|---|
| 保守路径 | 保留 `TermFocus`，在旁边塞入小表格 | 改动最小，沿用现有导航 | 1000 词仍围绕单词卡；行动区与表的选择权竞争；表格不会成为主循环 | 不推荐 |
| 干净目标 | 单列工具条 + 主表 + 下方双行动区；移除 TermFocus 主入口 | 最贴合 scan→decide→batch-apply；空间、焦点、状态所有权清楚 | 需要重构现有布局和组件接口；小屏需独立交互策略 | **推荐** |
| 分阶段干净路径 | 先替换为主表，保留现有 `TermActionPanel`；再将 occurrence 换成表 | 可验证核心 1000 行扫描，风险分段 | 短期内 action 仍是旧右栏/固定高度，视觉目标未完全兑现 | 可接受落地路径 |

## 推荐方案与落地压力测试（goudi）

**判定：Go，采用“分阶段干净路径”抵达干净目标。** [INFERRED · HIGH]

### 最小可行证明

做一个真实 1000 行/长 CJK 数据集上的垂直切片：工具条排序 + 30vh EditableTermGrid + 选行 + dirty 覆盖值 + 保留 action panel。证明用户可不离开表格完成 20 条不同字段编辑并定位下一条草稿。第二小步再将 occurrence 变为 27vh HV 表并加全选/取消全选。[INFERRED · HIGH]

**成功信号（可观察）：**

1. 在 1000 行中按 source/type/gender 排序后，当前 source 仍选中且 dirty 数不变。
2. 选行、编辑、滚动、定位下一草稿均在表格自身完成，不出现页面跳动或行错配。
3. occurrence 表能明确显示无 target 数据的 `—`，全选/取消全选与 apply 计数一致。
4. 409 后草稿仍可见、保存被阻止并提供刷新路径；现有 hook 已有“409 留草稿”基线。[KNOWN + INFERRED · HIGH；`useGlossaryReview.ts:136-144`]

**明确切除（第一步不做）：**

- 不做多术语批量字段编辑、复制/粘贴整张表、列拖拽/列持久化、服务端排序、完整 ARIA grid 键盘模型。
- 不为 occurrence target 编造前端派生规则；等后端返回明确 target/source 上下文契约。
- 不在第一步改 refine 的研究/确认语义，或将 refine proposal 自动写回 grid。

**停止规则：**若 1000 行实测中受控编辑格无法保持正确焦点/稳定 source key，或 30vh 表格无法在所支持浏览器流畅滚动，暂停后续布局迁移，先引入可编辑行虚拟化；若虚拟化破坏输入编辑/焦点，则缩小第一步到分页或服务端窗口化设计，不能带着错误行风险上线。[INFERRED · HIGH]

## 对抗性审查

| 攻击面 | 真实约束/风险 | 设计防线 |
|---|---|---|
| 1000 行 + 多个受控 input/select | 现有卡片结构每行字段多；全量挂载可能拖慢输入与滚动。[KNOWN · HIGH；`TermCard.tsx:75-168`] | 30vh、固定行高、200 行阈值后的稳定-key 虚拟化；先用目标数据测量，不凭空断言性能问题。 |
| 长 CJK 译文/理由 | `target`、`reason`、`note` 都是自由字符串，现有卡片会 `break-words`。[KNOWN · HIGH；`TermCard.tsx:170-182`] | 主表截断且可见全文路径；source/target 宽列横滚；理由移至证据列/详情，不改变行高。 |
| dirty 覆盖与排序 | dirty 只按 source 合并、save 时逐条并在每次后重拉列表。[KNOWN · HIGH；`useGlossaryReview.ts:54-76,108-134`] | source 是唯一 row key 和 selected identity；排序仅是 view，不能重建 dirty 或以索引识别行；保存期间锁排序/过滤变更或提示等待，避免视图与保存队列认知分叉。 |
| 409 stale | 当前实现保留 dirty、显示 stale/error，但 UI 没有冲突逐行比较。[KNOWN · HIGH；`useGlossaryReview.ts:136-144`] | 全局高优先 stale banner：禁用保存与 nlp-fix/refine apply，提供刷新；刷新后把草稿与新行并列标示“待复核”，不得静默覆盖。逐字段三方合并不进入首版。 |
| occurrence target 要求 | 当前 API 行没有 target 字段。[KNOWN · HIGH；`types.ts:176-190`] | 先显示明确缺省；由后端确认 `target`/`target_snippet`/缺失语义后才把目标列变成资料列。 |
| 三个滚动容器 | grid、occurrence、refine 都需要可见，嵌套时会抢滚轮。[COMMON · HIGH] | 受控高度 sibling panes；每块只有一个主滚动轴，窄高场景用 action tabs，禁止面板内再套列表 scroller。 |

## UML-ready 组件与契约草图（无实现）

```text
TermReviewWorkbench
  props: terms, filters, dirty, revision, saving, stale, error
  state: selectedSource, sort{field: source|type|gender, direction}, actionTab,
         gridScrollAnchor, occurrenceSelection
  events: selectSource(source), changeSort(sort), editTerm(source, patch),
          locateDirty(source), saveAll(), refresh(), selectAction(tab)

TermToolPanel
  props: filters, sort, visibleCount, totalCount, dirtyCount, saving, stale
  events: changeFilter(patch), changeSort(sort), locateNextDirty(), saveAll(), undoAll(), refresh()

EditableTermGrid
  props: rows{serverRow + effectiveDirtyPatch}[], selectedSource, sort, loading, error
  events: selectRow(source), editCell(source, field, value), undoRow(source), scrollAnchor(source)
  contract: rows keyed by source; sorted view never owns draft state; selected source survives sorting/filtering when visible

TermActionPanel
  props: source|null, effectiveFields, revision, stale, actionTab
  events: applyNlpFix(result), applyRefine(result), selectAction(tab)
  contract: no source => instruction empty state; stale => all mutating actions blocked

NlpFixAction
  props: source, effectiveFixFields, revision, stale
  state: occurrences, loadState, selectedOccurrenceIndexes, applyState, result
  events: selectAll(), deselectAll(), toggleOccurrence(index), applySelected(rows, revision)
  contract: selection key is source + occurrence.index; resets on source change; apply sends only selected rows

OccurrenceGrid
  props: occurrences, selectedIndexes, loading, error, targetAvailability
  events: toggle(index), selectAll(), deselectAll(), retry()
  contract: one HV scroller; target cell renders data or explicit unavailable marker

GlossaryRefineAction
  props: source, revision, stale
  state: researchState, proposal|null, conflicts, applyState
  events: research(source), confirmProposal(proposal, revision), retryConflicts()
  contract: research is read-only; only confirmation mutates; proposal expires on source/revision change
```

## 开放问题（须由产品/后端确认）

1. occurrence API 是否能提供 `source_text/source_snippet` 与 `target_text/target_snippet`？缺少译文时是未翻译、无对应 segment，还是权限/载入问题？[KNOWN gap · HIGH]
2. “更多 nlp-fix 输入字段”具体包含哪些？现有请求支持 `no_db`，但其用户语义、可编辑条件和权限未在前端类型注释中定义；是否需要扩展 reading/note，必须先改 API 契约。[KNOWN gap · HIGH]
3. 409 后“刷新”是纯重拉并保留 dirty，还是需要每行显示 server/current/draft 的复核流程？现有实现只保证草稿保留。[KNOWN · HIGH；`useGlossaryReview.ts:136-144`]
4. 桌面最小支持宽/高是多少？此值决定在何处从双行动区切到 tab，以及 source 固定列的最小宽度。[INFERRED · MED]
5. source、type、gender 排序需要只客户端排序当前已过滤载荷，还是对完整术语库的服务端全局排序？当前 fetch 只接受 status/search，未见排序参数。[KNOWN gap · HIGH；`useGlossaryReview.ts:34-37`]
