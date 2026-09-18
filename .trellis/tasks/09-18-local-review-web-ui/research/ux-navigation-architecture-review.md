# UX 导航与状态架构审查

## 结论

**条件 GO。** [INFERRED, HIGH] 四项修订服务同一件事：让审校者在繁中上下文中，以可预测、可撤销的键盘节奏处理未确认归因。当前实现尚未具备这些行为；先补齐下列必需调整，再做视觉润色。

## Clean target（geju）

阅读流仍是主界面，未确认行在其上形成一条短、明确的审校轨：

`章节待审计数 → 首条未确认 combobox →（有候选）确认 → 标旁白 → 下一条未确认`。

这条轨只改变浏览器内的 `dirty` 意图，底部“全部保存”才是唯一写入点。confirmed 是已完成阅读记录，mixed/state-free 是中性正文；它们不伪装成待审对象。角色 gender 仅能作为文字证据，不参与审校状态视觉。

## 不变量

1. `unconfirmed_count = auto + unresolved`，按每章现存 segment `meta.status` 计算；不是 manifest `status`。
2. `auto` 与 `unresolved` 才有 V/X；V 仅在现有 `speaker` 是非空字符串时可执行。X 对二者均可执行。所有三种本地操作均不发请求。
3. 当前章请求成功并渲染后，焦点才落到文档顺序第一条未确认 combobox；无未确认项时不抢焦点。
4. 未确认审校轨按文档段序。可确认行：`combobox → V → X`；无候选 unresolved 行：`combobox → X`。原生 `disabled` 的 V 可见但不会成为 Tab 停靠点，这是正确且必须写明的例外。
5. dirty operation 必须有同一份只读的“有效审校视图”：`confirm/assign` 显示为 confirmed，`narration` 显示为 state-free；撤销立即恢复服务器快照。该投影不得修改 `chapter` 或提交 API。
6. 状态文字与非色彩标记始终存在。颜色 token 只由审校状态决定：confirmed、unconfirmed、mixed/state-free 四类；gender 不得参与段落、combobox、chip，亦不应作为 inspector 色环。

## 实证发现与必需调整

| 优先级 | 发现与实际证据 | 必需调整 |
| --- | --- | --- |
| P0 | `build_book_payload()` 只投影 manifest 的 `index/title/status`，没有逐章读取或 `unconfirmed_count`：`trans_novel/speech_web.py:80-96`。前端 `ChapterSummary` 也没有该字段：`frontend/src/types.ts:3-7`；下拉只显示标题：`frontend/src/App.tsx:84-88`。 | API 为每章计算并返回 `unconfirmed_count`；更新 TypeScript 类型；option 显示如 `第 1 章 · 待审 2`。保留标题，不以数字替换标题。 |
| P0 | 章节成功加载仅 `setChapter(p)`：`frontend/src/hooks/useSpeechReview.ts:128-136`；没有 ref、effect 或 `.focus()`。当前 combobox 不接收 forwarded ref：`frontend/src/components/SpeakerCombobox.tsx:14-18,61-76`。 | 在“当前 selected 的章节 payload 已成功渲染”后，以 callback ref 或注册表聚焦首个 `isPending` combobox；切章无待审项时不聚焦。不可在每次 dirty/filter render 重复夺焦。 |
| P0 | feed 对每个 attribution-state 对话都渲染 combobox：`SegmentFeed.tsx:122-130`；且只要是对话即显示“标为旁白”：`SegmentFeed.tsx:149-159`。没有 V。故 confirmed/mixed 当前仍有 X，违反范围。 | 快捷区严格以 `status === "auto" || status === "unresolved"` 条件渲染：V、X 均不出现在 confirmed/mixed/state-free；V 产生 `confirm` dirty，X 产生 `narration` dirty。保持已确认的“更正说话人”产品能力，但不要把它伪装成未确认快捷操作。 |
| P0 | `addDirty` 仅保留操作：`useSpeechReview.ts:142-147`；feed 仍从原 `seg.meta` 取 status/speaker：`SegmentFeed.tsx:99,126,131-142`，marker 也只检查原 segment：`useSpeechReview.ts:92-99`。例如 V 添加本地 confirm 后，画面仍显示 `auto` 并仍在待审 marker。 | 集中派生 effective row state，供 chip、combobox 值、V/X 可见性、marker 与筛选共用。它只能读取 `segments + dirty`；保存与 undo 继续提交/删除原始 dirty operation。 |
| P1 | 当前 chip 仅把 confirmed 设为绿，其余 `auto/unresolved/mixed` 同用中性灰：`SegmentFeed.tsx:131-140`。而 inspector 仍把 gender 映射为粉/蓝色环：`CharacterInspector.tsx:10-13,26,36-41`。 | 建立 status token：confirmed 与 unconfirmed 视觉可区分，mixed/state-free 中性；保留状态文本。移除 gender 色环，只保留性别文字。禁止把 roster gender 传入或用于段落、combobox、chip 样式。 |
| P1 | 当前 native `<details><summary>` 位于每一行 combobox 之前：`SegmentFeed.tsx:117-120,122-130`；自然 Tab 在后续段会遇到其 summary。所有对话 combobox 也都是原生 Tab stop：`SpeakerCombobox.tsx:63-76`。因此不可能仅靠现有 DOM 顺序得到“未确认三步链”。 | **先定键盘边界。推荐：**把需求称为“审校快速路径”，而非声称全页所有 Tab stop 都消失。若验收坚持全局 Tab 严格只遍历未确认轨，必须另提供有名字的“完整文档控件”入口，使 confirmed 更正与原文展开仍可由纯键盘抵达；不得只把这些控件一律设 `tabIndex={-1}`。这是 PRD 34 的已确认更正能力与 PRD 47 严格 Tab 文案之间的真实产品冲突，需在实施前记录选择。 |
| P1 | combobox 有 `aria-haspopup/listbox`、`aria-expanded` 和名称：`SpeakerCombobox.tsx:63-68`，但 listbox 无稳定 `id`，触发器无 `aria-controls`：`SpeakerCombobox.tsx:90-101`。图标化 V/X 若照计划替换文字，现有可见文案将消失。 | 每个 popup 建稳定 id，trigger 加 `aria-controls`；保留 role/listbox/option 关系。图标 V/X 使用明确 `aria-label`（例如“确认段 12 的自动候选：一郎”“将段 12 标为旁白”）及 hover/focus tooltip。disabled V 要有可读原因（如相邻文案或 `aria-describedby="..."`）；不能指望 disabled button 自己承载 tooltip。 |

## Standards 与 Spec 两轴

### Standards

- [KNOWN, HIGH] 当前 combobox 已有部分 ARIA 状态，但缺失 popup 关联（上表证据）；补足可使控件的名称、展开状态、选项关系可测试。
- [KNOWN, HIGH] 原生 disabled button 不在 Tab 序列；因此“disabled V”与“每行必经 V”不能同时成立。采用不聚焦 disabled V 的序列，避免 `aria-disabled` 假装可操作。
- [INFERRED, HIGH] 不要把 document feed 改成 ARIA grid。已有 research 指出 grid 会引入独立方向键模式，正与 combobox 方向键冲突：`research/ui-information-ux-adversarial-review.md:31-32`。

### Spec

- [KNOWN, HIGH] 上述 P0 直接未满足 PRD 25、47–50；实现计划也明确承诺 API count、首焦点、V/X、status-only color：`prd.md:24-25,47-50,60,73-76`；`implement.md:24-31`。
- [KNOWN, HIGH] V/X 的 dirty-only 语义已有正确基础：App 的 narration 和 batch confirm 都只调用 `addDirty`：`App.tsx:31-53`；真正 API 调用仅在 `saveAll`：`useSpeechReview.ts:174-196`。补 V 时复用此边界，不新增即时提交路径。
- [KNOWN, HIGH] 服务端已拒绝无 attribution state 和 `mixed` 操作：`speech_web.py:174-203`。UI 只负责不提供错误 affordance，不能替代此验证。

## 最小 proof

1. **Python API fixture：**同章含 auto、unresolved、confirmed、mixed；`GET /book` 的 `unconfirmed_count` 等于前二者之和，且不等于 manifest `status`。现有 `test_book_payload` 只断言标题/index：`tests/test_speech_web.py:432-440`，不足以证明该契约。
2. **章节标签：**mock book 的两个 chapter 有不同 count；验证 option 同时含标题与正确“待审 N”。
3. **焦点轨：**fixture 故意交错 `details`、confirmed、auto、无候选 unresolved、mixed。chapter load 后 active element 是首个 auto combobox；Tab 为其 V、X、下一 unresolved combobox，跳过 disabled V 至 X。此测试必须明确断言所采用的“快速路径/完整控件入口”决定。
4. **本地有效视图：**点击 V 或 X 不调用 `submitBatch`；V 后行从 marker 和 unconfirmed token 移除，X 后不再显示对话快捷区；撤销后两者恢复。点击“全部保存”前后再断言 API 调用边界。
5. **可访问状态：**V/X 可按 role/name 找到；无候选 V 为 `disabled` 且关联理由；popup 有 `aria-controls` 指向 listbox；改变同一角色的 `gender` 不改变段/combobox/chip class 或 token。

## Cuts 与 stop rule（goudi）

- **Cut：**主题动画、快捷键扩张、ARIA grid、按 gender 上色、图标无文字名、即时写盘、为解决 Tab 顺序而隐藏 confirmed 更正能力。
- **Stop：**在 API count、焦点/快速路径、V/X dirty-only、effective row state、status-only 色彩五项 proof 全绿前，停止合并任何视觉增强。若“全局 Tab 严格跳过所有非未确认控件”与“confirmed 可纯键盘更正”未被产品明确取舍，停止实现键盘顺序；这不是可由 CSS 修复的问题。
