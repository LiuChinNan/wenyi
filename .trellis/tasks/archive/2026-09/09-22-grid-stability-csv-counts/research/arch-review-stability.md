# Grid stability + CSV grep counts：架构审查（Oracle）

## 结论

**Go：CSV batch + frozen source order 是正确根治，不是 fan-out 的节流补丁。** 现状每个 filtered source 都会走一次 occurrence GET；该端点实际调用 `grep_term` 扫书。一次 list response 附带 CSV snapshot map 可把 count 网络请求从 `N + 1` 降为 `1`，不增加 LLM 调用、不要求后端排序。 [KNOWN + COMPUTED · HIGH；`useGrepCounts.ts:16-46`、`api.ts:97-102`、`speech_web.py:190-213`]

## 所有权与冻结契约

| Concern | 唯一 authority | UI / implementation contract |
|---|---|---|
| Live glossary row | `GlossaryStore` → `build_glossary_payload` → `useGlossaryReview` | `target/status/keep`、revision、dirty merge 都是 live DB 事实。hook 是 list response 的唯一写入点。 [KNOWN · HIGH；`speech_web.py:135-187`、`useGlossaryReview.ts:23-78`] |
| CSV grep count snapshot | Backend list builder | 后端在**每次 glossary list load**读一次 CSV，以 CSV `term` 与 live `source` 做精确键匹配；前端绝不解析 CSV、规范化键、或回退调用 occurrences。CSV-only key 不进 response。 [KNOWN + INFERRED · HIGH；CSV key `term`: `export.py:386-425`；live key `source`: `speech_web.py:166-181`] |
| Count wire shape | List payload，独立于 `GlossaryTermRow` | `grep_counts_available: boolean` + `grep_counts: Record<string, number>`。`available=false` 时 record 必为 `{}`；`available=true` 且 source key 缺失代表 **unknown/missing snapshot entry**，不是 `0`。显式 `0` 才是 CSV 已知零。record 保持“快照数据”不污染 live DB row 形状。 [INFERRED · HIGH] |
| Confirmation dimension | `filters.confirmation`，以 live `term.keep` 判断 | `unconfirmed = status === "ok" && keep === false`；`confirmed = keep === true`；`all` 不加 keep 限制。`verdict` 仍是 evidence 分类，不能复用为确认状态。默认 `status="ok"`、`confirmation="unconfirmed"`。 [KNOWN + INFERRED · HIGH；live `keep`: `speech_web.py:176-180`；现有 filters 无 confirmation: `useGlossaryReview.ts:11-21`] |
| Frozen visual order | `TermReviewWorkbench` | `frozenSourceOrder: string[]` 属于 view state。只在用户**完成 sort/filter intent 对应 list payload**时 materialize；refresh/count payload 只更新 cell 值。仍匹配的 source 保持原相对顺序；新匹配 source 追加到末尾，下一次显式 sort/filter 才重排。 [INFERRED · HIGH] |
| Selection | Workbench | `selectedSource` 是 source identity。确认导致该 row 离开 unconfirmed view 属于合法过滤；从旧冻结序列选下一个 retained source，再滚到它，不能全表重排或仅清空选择。 [KNOWN + INFERRED · HIGH；resolve 确实 `set_keep(True)`: `speech_web.py:643-694`] |

### Backend matching / drift

后端负责 `CSV term → live source` 的 exact match，返回当前 live list 中命中的键；前端只查 record。CSV 有而 DB 无的 source 不呈现；DB 有而 record 无的 count 呈现 `—`。CSV 是 export 时 `_count_term_occurrences` 的结果，不声称与当前 DB/文本同步。 [KNOWN · HIGH；`export.py:403-425`]

## 对抗性发现

| # | Finding | Severity | Cheapest guard | Keep / reject |
|---|---|---:|---|---|
| 1 | **现有 progressive count 到达必然重排。** Workbench 将 `grepCounts` 纳入 sort memo；pending 以 `-1` 参与比较。`useGrepCounts` 每个成功请求各 `setCounts` 一次。因此每个到达结果都可改变 visible row order。 [KNOWN · HIGH] | H | 删除 `useGrepCounts` 和 grep-count-driven sort dependency；count map 随单一 list payload 到达，顺序来自 `frozenSourceOrder`。 | **KEEP — root fix** |
| 2 | **现有 filter list response 可乱序覆盖。** `loadList` 捕获当时的 `status/search`，直接 `setTerms`/revision；没有 abort、request id 或 current-filter comparison。先发 A、再发 B、A 后返回时会覆盖 B。 [KNOWN · HIGH] | H | hook 为每个 `loadList` 分配递增 request sequence（或 AbortController）；仅最新 filter request 可写 `terms/revision/error`。把 applied list epoch 暴露给 Workbench，供冻结顺序。 | **KEEP — blocker** |
| 3 | **默认待审 view 下，采纳会合法移除当前行。** resolve 明确 `set_keep(True)`；现有 Workbench 只在 source 不可见时 `setSelectedSource(null)`。这不是重排 bug，但清空 selection 会中断连续审校。 [KNOWN · HIGH] | M | refresh 前记录 selected source 在 frozen order 的位置；新 list 中选同位置的下一 retained source，否则上一条；仅 retained order 不变。 | **KEEP** |
| 4 | **全局 CSV 不可用与单 source 缺 CSV entry 必须分开。** export 可以生成明确 `grep_count=0`；而 live glossary payload 和 CSV 都以不同 key source 提供数据。把缺 key 归零会把“无 snapshot”伪装成低频。 [KNOWN · HIGH] | H | wire 上同时保留 global `grep_counts_available` 与 record；`false/{}` → gray column + 精确 tooltip，`true`/missing key → `—`，`0` → `0`。禁止 occurrence fallback。 | **KEEP — acceptance critical** |
| 5 | **CSV count 是 snapshot，不是 live occurrence truth。** export 在其运行时调用 `_count_term_occurrences`，而 occurrence endpoint 在请求时直接 grep；两者时间点不同。未发现真实 drift 样本，不能把“值不同”当当前 defect。 [KNOWN · HIGH；drift example 未证实] | L | 文案/contract 标为 CSV snapshot；值到达不自动 re-sort、不做 per-row refresh。 | **KEEP contract; REJECT live-refresh feature** |
| 6 | **sort change while list request pending** 是未来冻结实现的组合路径，当前代码没有 frozen order，无法证明具体错误。 [GUESS · LOW] | — | 不加独立 state machine。现有 filter request sequence 加上“收到当前 payload 时使用最新 sort materialize”已足够；旧 payload一律丢弃。 | **REJECT as independent finding** |
| 7 | **CSV duplicate `term` / key-normalization policy** 未见真实 CSV 重复或需要宽松匹配的实例；不能凭空加入 lower/trim/fuzzy join。 [GUESS · LOW] | — | exact string match；若 validation 发现重复，作为 export/data-quality 诊断单列，不在 UI 猜测合并。 | **REJECT speculative normalization** |

## 分阶段 verdict（geju → goudi）

### Phase 1 — contract vertical slice

1. 扩展 list payload 为上述 batch record + availability flag；后端一次读取 CSV，不改变 CSV/export，不加排序参数。
2. 删除 `useGrepCounts` 及所有 count 触发的 occurrence GET；occurrence GET 仅保留用户打开当前词行动区的用途。
3. 增加 `confirmation` filter，默认 `ok + unconfirmed`；明确它和 `verdict` 独立。

### Phase 2 — order stability

1. hook 加 filter-response sequence guard 与 applied list epoch。
2. Workbench 在当前 intent 的 list payload 到达时生成 `frozenSourceOrder`；后续 refresh 保留 retained relative order、追加 newly eligible rows。
3. adopted/saved term 因 `keep=1` 离开待审 view 时，按旧冻结序列邻居转移选择。

### Proof / stop rule

- Network：每 list load 仅一个 glossary request；零 count-related occurrence GET。
- 连点首行 10 次、list/count state settle 后 source sequence byte-for-byte 不变。
- 无 CSV：固定 count column gray，header/cell tooltip 都为 `trans-novel glossary export <input>`。
- CSV count proof 必须先在当前文件实证 source 与值；`波多江=2239` 目前未独立证实，不得写为验收预期。 [KNOWN · LOW；`ui-brainstorm-stability.md:11`]
- 完成上述即停止。无实测滚动问题，不引入 virtualizer；不做 live count、自动新 CSV 重排、服务端 sorting、occurrence target 或 LLM 调用。 [INFERRED · HIGH]

## Frozen contract list

1. **Count authority:** `glossary_candidates.csv.grep_count` 是 count SSOT；occurrence endpoint 不是列表 count provider。 [KNOWN · HIGH]
2. **Shape:** `grep_counts_available:boolean` 与 `grep_counts:Record<source, non-negative integer>` 总是同现；unavailable 使用 `false` 和 `{}`。 [INFERRED · HIGH]
3. **Missing semantics:** record missing key = unknown snapshot entry；zero = known zero；不可 fallback grep。 [INFERRED · HIGH]
4. **Order:** network completion、count availability、dirty creation、selection 不可重排；只有用户 filter/sort intent 或 row 不再匹配 filter 可改变 membership/order。 [INFERRED · HIGH]
5. **Keep semantics:** confirmation 使用 live `keep`，不使用 `verdict`；unconfirmed 默认是 live `status=ok && keep=false`。 [KNOWN + INFERRED · HIGH]
6. **Cost boundary:** no LLM calls、no backend sort、no N-request count fan-out、no virtualizer、no CSV format rewrite。 [KNOWN + INFERRED · HIGH]
