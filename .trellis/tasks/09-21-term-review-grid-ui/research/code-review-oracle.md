# Term Review Grid 代码审查（Oracle）

## 摘要

**有 4 个应修复项，其中 `no_db` 经“全部保存”静默失效和 term 切换后的旧响应回写是合并阻塞项。** [KNOWN · HIGH]

此 UI 现在采用“**hook 持久事实 + workbench 视图编排 + leaf action 本地瞬态状态**”模式：`useGlossaryReview` 持有 terms/dirty/revision/stale；`TermReviewWorkbench` 持有 source 选择、排序、定位和 action tab；Grid 只发 patch；occurrence/refine 各自持有请求中的临时状态。此分层比旧 `App` 的卡片导航干净，且不是无意义 prop-drilling：Workbench 传的是页面显式控制面。 [FRAME · LOW；`useGlossaryReview.ts:23-30`、`TermReviewWorkbench.tsx:34-40`、`GrepScroller.tsx:27-31`、`RefineChat.tsx:16-22`]

## Verdict

| Finding | Severity | Evidence | Cost / cheapest guard | Verdict |
|---|---|---|---|---|
| **`no_db` 被放进 grid 的 dirty/“全部保存”路径，但 `/glossary/fix` 完全不读取它。** 用户勾选后，`saveAll` 会发送 `no_db: "1"`，hook 随后清空 dirty；服务端仍走 DB-backed `fix_all`。这不是 no-op 提示问题，而是 UI 表示的 no-DB 语义未执行。`no_db` 仅受 `/nlp-fix-apply` 行协议支持。 [KNOWN · HIGH] | H | Frontend send: `useGlossaryReview.ts:120-131`; grid edit: `EditableTermGrid.tsx:96`; API type: `types.ts:122-135`. Backend `/fix` 传给 `fix_all` 的字段清单不含 `no_db`: `speech_web.py:606-620`; `/nlp-fix-apply` 才分流 `no_db`: `speech_web.py:744-755,771-790`; pack field exists: `nlp/fix_io.py:37-52`. | **低。** 首版把 `no_db` 仅留在 Nlp Fix 作用域，别加入 `GlossaryDirtyOp` / `GlossaryFixRequest` / 全局 grid save。若产品要求它是术语表字段，先有 `/glossary/fix` 写契约和列表读取投影，再显示格。 | **KEEP — blocker** |
| **所有 text/select cell 的 `onBlur` 都写 dirty，即使值未变。** 聚焦 `target` 后不编辑再 Tab，`EditableText` 仍调用 `onCommit`；hook 必建/合并 dirty。select 同理。新测试必须在输入后 `tab()` 才观察 dirty，正说明提交点改到 blur；但没有“未改再 blur 不产生草稿”的保护。会制造假的未保存条目和额外 `/fix` 写入。 [KNOWN · HIGH] | M | `EditableText` 无比较即 `onBlur`: `EditableTermGrid.tsx:120-122`; select 无比较即 edit: `EditableTermGrid.tsx:84-90`; dirty 总会新增/合并: `useGlossaryReview.ts:56-76`; tests 以 Tab 触发提交: `GlossaryGrid.test.tsx:126-135`. | **低。** cell 内只在 `event.target.value !== value` 时 commit；checkbox 已由 `onChange` 正确只在切换时提交。 | **KEEP** |
| **term 切换不使旧异步响应失效。** A 词 occurrence 请求未完成时切到 B，A 的 `.then` 仍可覆写 B 的 occurrence；此时 apply 会用当前 B `term` 配上 A 的 `idx`。Refine 的 conflicts 与 research proposal 同样可在切词后回写旧词结果。此路径不依赖猜测的 API 行为，代码没有 cancellation、request id 或 current-term 检查。 [KNOWN · HIGH] | H | Occurrence effect reset 后无 cleanup，旧 promise 直接 `setOccurrences`: `GrepScroller.tsx:33-51`; apply 将当前 `term` 与当前 occurrences 的 idx 组装: `GrepScroller.tsx:78-104`. Refine effect/research 同样直接 set state: `RefineChat.tsx:24-56`; selected source 可任意行点击变更: `EditableTermGrid.tsx:63-75`. | **低。** 每个 term-bound effect 用 cleanup `active` 标志或 request sequence，兑现前确认仍是同一 source；research proposal 也必须随 source 失效。无须加 API 或 LLM 调用。 | **KEEP — blocker** |
| **新 Grid/ToolPanel 从标记为 LEGACY 的 `TermCard` 导入 `isGlossaryTypeValid`。** 规则本身未重复，但领域校验的 owner 被遗留展示组件倒置；未来删旧卡会破新工作台。 [KNOWN · HIGH] | L | Imports: `EditableTermGrid.tsx:5`, `TermToolPanel.tsx:2`; legacy 声明与定义: `TermCard.tsx:1,16-18`; 类型白名单 SSOT 已在 `types.ts:161-169`. | **低。** 将 predicate 移到 `types.ts`（或直接用该常量）并让旧卡反向导入。 | **KEEP** |
| **409/stale 门禁覆盖四条写路径；无发现。** save、adopt、NLP apply、refine confirm 都在 UI 禁用或 handler 早退，后三者/Hook 对 409 置 stale；后端 revision guard 也保证零写。NLP/refine 成功后刷新，不增加 LLM 自动调用。 [KNOWN · HIGH] | — | Save: `TermToolPanel.tsx:144-152`; adopt: `TermActionPanel.tsx:55-68` + `useGlossaryReview.ts:85-103`; NLP: `GrepScroller.tsx:80-110`; refine: `RefineChat.tsx:60-75`; backend revision guards: `speech_web.py:595-599,738-742`. | 保持。Research 仍只由用户按钮触发: `RefineChat.tsx:39-56`。 | **ACCEPT** |
| **Occurrence 的“译文”明确渲染 `—`，没有伪造前端字段；NlpFixRow 的 `no_db` 名称也匹配后端。** [KNOWN · HIGH] | — | UI disclosure: `OccurrenceGrid.tsx:61-64`; frontend row key: `types.ts:193-206`; occurrence response只有 source-side字段: `types.ts:176-184`、`speech_web.py:201-213`; backend reads `no_db`: `speech_web.py:751-782`. | 保持。不要为 target 列追加前端 fallback。 | **ACCEPT** |

## SSOT、命名、成本判断

- `selectedSource`、`sort`、`scrollTarget`、`actionTab` 在 Workbench；它们是 UI 状态，不应进 hook/API。`dirtyBySource` 是由 hook SSOT 派生，不是第二草稿库。 [KNOWN · HIGH；`TermReviewWorkbench.tsx:35-65`]
- `source` 作为 row key、selection、scroll identity 一致；没有 index-key 排序错误。 [KNOWN · HIGH；`EditableTermGrid.tsx:59-75`]
- `OccurrenceGrid`、`TermToolPanel`、`TermReviewWorkbench` 名称可读；`idx`、`NLP` 是既有 API/领域缩写，可保留。`op`、`e` 仅为局部短生命周期变量，可保留。 [COMMON · HIGH]
- `target unavailable`、`extra`/`alias_to`/`no_db` 的空值是已有 API 缺字段的显式显示/编辑初值，不是新增格式 fallback。真正不可接受的“假能力”是把 `no_db` 接到错误的 `/fix` 协议，见 blocker。 [KNOWN · HIGH]
- 本次没有新增自动 LLM 调用或服务端排序/额外列表 fetch；排序是本地派生。保留此成本边界。 [KNOWN · HIGH；`TermReviewWorkbench.tsx:41-65`、`api.ts:69-75`、`RefineChat.tsx:39-56`]

## Rejected as too edge / 不进入决策

1. **全局串行化所有 action 写入 — REJECT。** NLP apply 与 refine confirm 可在两个 pane 同时操作；一方成功后另一方会得到已处理的 409，而非静默覆盖。再抬升一个跨 action in-flight coordinator，只为少一次可见冲突，复杂度高于收益。 [KNOWN · HIGH；`TermActionPanel.tsx:65-98`、`speech_web.py:738-742`]
2. **首版引入可编辑虚拟化 — REJECT。** 当前没有 1000 行实测表明 `max-h-[30vh]` 原生表格失效；虚拟化会扩大焦点/编辑稳定性问题。此是假设，不参与当前决定。 [GUESS · LOW；`EditableTermGrid.tsx:47-110`]
3. **现在抽取 status/verdict option 常量 — REJECT。** 新旧/LEGACY 工具条确有相同字面量，但未找到字面量已漂移的实例；为潜在漂移重构不是本次必要修改。 [KNOWN · HIGH；`TermToolPanel.tsx:72-97`、`TermToolbar.tsx:34-60`]
4. **新增 occurrence target 后端字段或服务端排序 — REJECT。** 当前 UI 已诚实显示 target 缺失，且 GET 只接收 status/search；本审查范围不要求 Python/API 层工作。 [KNOWN · HIGH；`OccurrenceGrid.tsx:61-64`、`api.ts:69-75`]
