# 对话审校 Web UI 设计建议（本地 localhost）

- **范围**：仅本任务的设计建议层（planning/design lane）。只写 `research/`。
- **读者前提**：使用者是**不读日文的繁體中文读者** `[KNOWN]`。主阅读路径 = 全章繁體中文译文；日文原文仅作辅助。
- **原则**：主阅读用清晰、大号、舒适字号的繁體中文；性别色（女粉/男蓝）是**辅助线索，不得成为唯一识别方式**。

## 1. 仓库事实（已核实，非设计建议）

以下均来自本仓真实文件，与 UI 设计建议分离。

| 事实 | 证据 |
|---|---|
| 状态布局：`state/<book>/{manifest.json, chapters/ch{n}.json, analysis.json, events.jsonl, ...}` | `pipeline/runstore.py`；实目录 `state/<book>/` |
| 章节 JSON：`title`/`title_translated`/`status`/`segments[]`；每段含 `index`/`source`(日文)/`kind`/`target`(繁體中文)/`anchor`/`resource_href`/`cont`/`polished`/`meta` | `state/.../chapters/ch10.json`（`segment count=224`，`kind=text`） |
| 对话段 `meta`：`speaker`（字符串或 null）、`conf`（数值）、`status` ∈ {`auto`/`unresolved`/`confirmed`/`mixed`} | `state/.../chapters/ch10.json:61-127`（例：`index=4` `speaker="ＯＬさん"` `conf=0.95` `status="auto"`；`index=5` `speaker=null` `conf=0.9` `status="unresolved"`） |
| 角色记录字段：`source`（日文名）/`target`（中文名）/`reading`（假名）/`gender`（男/女）/`aliases[]`/`pragmatics{tenor,deixis,stance,act,modality,register,target_voice}`/`human`/`age`/`note`/`sexual_*`/`illustrate_reference`/`first_chapter` | `state/.../analysis.json`（`characters` 共 18 条；例 `ＯＬさん`→`上班族女性`，`gender=女`，`aliases=["お姉さん","ＯＬさあん"]`；`大海渡幸代` `gender=女` `first_chapter=5`） |
| 自动归因候选白名单 = 角色 `source` + `aliases` | `trans_novel/agents/dialog_attribution.py:56-66`；`pipeline/understanding.py:573-617` |
| 自动归因跳过 `confirmed`/`mixed`；对模型判定的非对话段清除 `speaker`/`conf`/`status` 键 | `dialog_attribution.py:340-355,458-503` |
| 既有 `speech fix` 在 `store.lock()` 下写入 `speaker`/`conf=1.0`/`status="confirmed"`，整章原子写，并追加 `speech_fix` 人工事件（`provenance="human"`） | `trans_novel/cli.py:2587-2614,2679-2698`；`runstore.py:190-204,404-422,531-542` |
| `manifest.chapters[]` 提供书籍/章节枚举：`index`/`title`/`title_translated`/`status`/`href` | `state/.../manifest.json`（`chapters` 21 章，`status="done"`） |
| 既有 CLI 无「清除说话人」操作、无章节角色白名单校验；Web UI 需补「候选限定为章节角色」 | `cli.py:2583-2586,2601-2614,2670-2698`；研究 `speech-review-ui-contract-and-ux.md` |

## 2. 主屏信息架构（IA）

推荐**三区 + 顶部栏 + 底部批量保存条**：

- **顶栏**：书籍下拉（来自 `manifest.chapters` 所在 book 枚举）+ 章节下拉（`manifest.chapters[]`）+ 当前章节标题（`title_translated`）。
- **左栏 · 角色选择器**：该章角色清单，按性别分组（女性/男性/其他）。
- **中央 · 审校流**：全章段落连续阅读流，对话行内嵌说话人槽（字幕/翻译编辑式）。
- **右侧或内联 · 详情面**：选中段落的日文原文 + 候选角色的 `pragmatics` 详情（`tenor`/`deixis`/`stance`…），供消歧。
- **底部 · 批量保存条**：脏改动计数 + 「保存全部」按钮（显式触发才写盘）。

设计要点 `[INFERRED, HIGH]`：
- 阅读主体是**连续流**（非静态表格），像字幕编辑/翻译工具：一段接一段向下滚，对话行比旁白更醒目。
- 状态/筛选放**吸顶工具条**（sticky），不随滚走。

## 3. 逐行 / 卡片解剖

每个**对话行**（dialogue row）：

```
[状态chip] [说话人chip(性别色环)] [置信度细条]  [繁體中文译文(主)]  [日文原文(辅助, 可折叠)]  [操作: 改说话人 / 标旁白]
```

- **状态 chip**：文字标签 + 颜色（见 §7）。
- **说话人 chip**：显示当前/已选说话人；外环用性别色（女粉/男蓝），**且**附文字性别标签（男/女），不单靠颜色。
- **繁體中文译文**：主内容，大号、舒适行距（≥1.6），清晰无衬线或衬线中文。
- **日文原文**：小一号、弱化色、默认**可折叠**（读者不读日文）；保留以便核对。
- **置信度**：`meta.conf` 用一条细进度条呈现，不占主阅读。
- **脏标记**：已改未存 = 橙色圆点，右侧或行首。
- **操作**：`改说话人`（打开角色选择器）、`标旁白`（切到 §8 样式）。

每个**旁白/非对话行**（narration row，见 §8）：
- 无说话人槽；正文以连续散文呈现，字号略小、行距放宽、弱化边框，视觉上与对话行分明。

## 4. 全章繁體中文上下文 + 日文辅助的呈现方式

- **主阅读 = 全章繁體中文译文连续流**：把整章 `segments[].target` 顺次排布，读者可顺读上下文判断说话人。这是「不读日文也能审校」的核心。
- **日文原文 = 辅助层**：每行下方小字，默认折叠/弱化；点开展示 `source`（`「…」` 引文、多破折号等特征）。
- **上下文窗口**：审校某行时，可见其**前几段旁白/对话**（从有序 `segments` 派生，无需新字段 `[INFERRED, HIGH]`），帮助定位「这句话该谁说的」。
- 字号/行距：正文 ≥ 16px、行距 ≥ 1.6，对比 ≥ 4.5:1（WCAG 1.4.3）`[INFERRED, MED]`。

## 5. 滚动 / 选中 / 详情交互

- 对话流是**可滚长列表**；吸顶工具条常驻。
- **选中行**高亮 + 自动居中（autoscroll 保持可见）。
- **详情**：选中行触发右侧详情面（日文原文 + 选中角色的 `pragmatics`），消歧用。
- **跳到下一未解析**：快捷键直达下一 `unresolved`（`speaker=null`）。
- **离开提醒**：仅当存在脏改动时，切换书籍/章节/离开页面前弹确认框（`beforeunload` + 模态）；无脏改动则静默切走 `[INFERRED, HIGH]`。

## 6. 角色选择器（说话人选择）

- **候选限定为该章角色**（复用归因白名单 `source` + `aliases`）`[INFERRED, HIGH]`。
- 按性别**分组**：`女性角色` / `男性角色` / `其他`。
- 每条角色项展示：
  - **中文名 `target`**（主，大号）
  - **日文名 `source` + 假名 `reading`**（辅助小字）
  - **性别标签 `gender`（男/女）+ 性别色环**（女粉/男蓝，辅助，非唯一线索）
  - **别名 `aliases[]`**（小字，帮助消歧）
  - 点开详情显示 `pragmatics`（`tenor`/`deixis`/`stance`…）
- 选中某角色 → 赋给当前对话行说话人（进入脏状态）。
- 键盘：方向键浏览、`type-ahead` 搜索（`source`/`target`/`aliases` 全搜）、`Enter` 选定、`Esc` 收起（W3C Combobox/Listbox 模式 `[INFERRED, HIGH]`）。

## 7. 状态 / 脏状态 / 可读性颜色系统

**原则：颜色只做辅助，文字标签永远在场（WCAG 1.4.1 颜色使用）**。

| 状态 | 颜色 | 文字标签 | 说明 |
|---|---|---|---|
| `auto` | 琥珀 | `自动` | 自动归因，未人工确认 |
| `unresolved` | 灰 / 红描边 | `未定` | `speaker=null`，需人工指派 |
| `confirmed` | 绿 | `已确认` | 人工锁定，后续自动归因跳过 |
| `mixed` | 紫 | `混合` | 归因跳过状态 |
| 脏（未存） | 橙圆点 | `未保存` | 客户端易失态，不写盘 |

- **性别色（辅助线索，非唯一）**：女=粉、男=蓝，作为角色项与说话人 chip 的**外环/边框**；必须搭配文字性别标签 + 图标，确保色弱用户也能区分。
- 焦点环 ≥ 2 CSS 像素周界、对比 ≥ 3:1（WCAG 2.4.13）。

## 8. 非对话 / 旁白的视觉处理 + 保存语义

- **视觉**：旁白段以连续散文呈现（无说话人槽、字号略小、行距放宽、弱化边框），与对话行明确区分；标旁白操作把该段切到此样式。
- **保存语义（待主上定案，见 §10）**：标旁白后，保存时需写出与「自动归因跳过/清除」兼容的持久化。现有事实：自动归因对模型判定的非对话段**清除** `speaker`/`conf`/`status` 键（`dialog_attribution.py:340-355,458-500`）。人工标旁白若要被后续归因尊重，需要明确它落到哪个字段/状态。

## 9. 键盘与响应式

- **键盘**：`↑/↓` 在对话行间移动；`Enter`/`F2` 打开角色选择器；选择器内 `↑/↓` 浏览、`type-ahead`、`Enter` 选、`Esc` 收；`Ctrl/Cmd+S` 触发「保存全部」；`Esc` 收起详情面。所有可交互元素键盘可达，焦点可见（skip-link 跳顶栏）。
- **响应式**：窄屏单列；角色栏收成抽屉；日文原文默认折叠；批量保存条固定底。
- **不自动落盘**：所有改动停留在客户端易失态，仅「保存全部」经 `RunStore` 契约（`lock()` + 原子 `save_chapter()` + `log_event()`）写回 `./state/<book>/`。

## 10. 留给主上的产品决策（最重要一个）

**决策：「标记为非对话/旁白」的持久化字段与自动归因兼容语义。**

现有事实（`[KNOWN, HIGH]`）：自动归因只认 `meta.speaker`/`status` 判定可审对话；模型判定的非对话段会**清除** `speaker`/`conf`/`status` 键。人工「标旁白」若要生效，需定案写入什么。

选项（请主上选一并定案）：
- **A**：标旁白 = 把段落的对话键清除（`speaker`/`conf`/`status` 移除），与模型非对话行为一致，最简、零新字段。
- **B**：标旁白 = 新增显式状态（如 `meta.status="narration"` 或专用键），自动归因需增分支跳过；语义更明确但改动管线。
- **C**：标旁白 = 保留为 `speaker=null` + 某标记，归因视 `null` 为未解析（现状 `unresolved` 即 `speaker:null`），仅靠「未解析」驱动。

**推荐 A**：与既有「清除对话键」行为一致，改动最小、无新字段；若主上要更强的人工锁定语义再选 B。

> 其余待决（较低优先）：首版**筛选维度**（按 `status`/`speaker null/non-null`/`conf` 阈值，均可从已载 `meta` 派生，无需新字段 `[INFERRED, HIGH]`）；首版是否含**「清除说话人」**操作（现 CLI 无此操作，`cli.py:2601` 要求非空）。
