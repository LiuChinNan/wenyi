# PRD：修复 consistency/understanding 全表 glossary 注入 400 族

> 前序：`10-23-title-batch-glossary-overflow`（已归档）R1+R3+R4+R5 已定型；
> spec 契约见 `.trellis/spec/backend/prompts-conventions.md` §21。
> 证据档案：旧任务 `research/r2-injection-sites.md` / `r2-similar-injection-risk.md`。

## 问题（已实证）

两处调用把全量 `terms_active()`（实测本书 4018 条 = 408,035 字符 ≈ est 272,024 token）
塞进单次请求，超请求总帐 ledger = 100,000（`cfg.llm.max_tokens`，2026-10-23 主上定案：
即每请求 input+output 总额——本地 vLLM 单进程可达 200k，两并发进程各分 100k）：
即总帐的 **~2.7 倍**（[LEGACY] 修复前旧口径按 探针 180,000 − reserve 100,000 = 80,000
计为 3.4 倍，探针实测 180,000 仍有效作服务端现实校验）。同族失败类别 = 本次 title_translate 400。

- **站点 A** `agents/consistency.py:49`（`ConsistencyChecker.check`）：
  单请求（cheap tier）= 全表 glossary + 各章摘要片段（每章首 3 段/尾 2 段截 600 字，
  本书 37 章 ≈ 22k 字符）→ `issues` JSON。无分批。`pipeline.consistency_qa`
  开关默认关，但 `config.yaml:50` 主上已改为 `true` → 本轮管线就会撞。
- **站点 B** `pipeline/understanding.py:1060`（`UnderstandingService._translate_titles`）：
  与修复前 `translation.py` **同形 bug**（同一 TITLE_TRANSLATOR_USER 模板），
  全表在批循环外渲染注入每批；无 R3 探针/预算切分。测试面向入口
  （`tests/test_assemble.py:1166`、`tests/test_orchestrator.py:2181`），
  生产标题走已修的 `TranslationService.translate_titles`。

## 停合併理由回顾（为何未并入前任务）

S1 consistency 分批策略未定（QA 语义是「摘要文本对照表锚点」，拆批次要保检测面）；
S2 共享 helper 需跨档抽取（重构越界）；S3 校验面不可达（consistency_qa 当时默认关）。
本轮任务逐一解决：S1 在 design 定案，S2 显式抽模块，S3 验收含实开 QA 路径。

## 需求

### R1（站点 A 修复：consistency 命中子集 + 摘要分块检测面）

- 对照表注入从全表改为**按扫描文本命中子集**：
  `GlossaryStore.terms_in(snapshot, 本块摘要文本)`（SSOT matcher，禁另写）。
- 摘要检测面改**分块**：按章序连续成块、相邻块 1 章重叠（跨块边界处的章在
  相邻两块都可见），块体量受 R3 预算约束自动切分；每块一次 cheap 请求，
  `issues` 合并返回。
- 语义锚点论证（写入 design）：漂移检测 = 摘要译文 vs 表内 target 单一 SSOT，
  不依赖跨块模型自比对 → 分块对「术语译法漂移」无损；跨章代词性别/文风
  漂移的跨块对比降级为「重叠章可见对」，诚实标注该边界。
- 摘要重构：`_chapter_digests` 改产出结构化块列表（label + snippet），
  字符上限行为不变。

### R2（站点 B：understanding 标题路径——Prove-first 分叉）

- **步 0 必证**：grep 全仓 `_translate_titles` 调用面（生产入口 vs 仅测试消费）。
- **无生产流量分支（大概率成立）**：该实现与 `TranslationService.translate_titles`
  为语义双胞胎（仅相邻章 digest 拼接与 style 差异）→ **Delete 重复实现**，
  两个测试消费点（`tests/test_assemble.py:1166`、`tests/test_orchestrator.py:2181`）
  改道真实服务（测试改道属契约变更，逐条列实现报告）；双胞胎即销，
  第二次 400 隐患不再存在。
- **有真实调用分支**：退回原修法——循环外快照一次（rowid 缓存契约不动），
  循环内 `terms_in` 命中渲染 + 共享探针/预算/折半（经 R3 模块），
  digest 对位（numbered 槽位）保持不变。

### R3（共享预算 helper 抽取）

- 新模块 `trans_novel/llm/budget.py`（**llm 包**——agents 与 pipeline 双向可依赖，
  避免 agents→pipeline 依赖反转）承载：
  `_PROMPT_CHARS_PER_TOKEN`（1.5 保守比）、`estimate_prompt_tokens`、
  批递归折半切分（纯函数，无 LLM 依赖，即 title 任务的 `_split_title_batch` 泛化名）、
  `probe_server_window`
  （httpx GET /models → `max_model_len`，事件 `prompt_budget_probe[_failed]`）。
- `translation.py` 既有引用改为转发 re-export（既有测试导入路径不破）。
- **请求总帐语义（2026-10-23 主上定案，Option A）**：
  ledger = `cfg.llm.max_tokens`（100,000）= 单请求 input+output 总帐，必须被尊重
  （本地 vLLM 单进程 200k，两并发进程各分 100k）。落点三处：
  1. **base 层 clamp**（`LLMClient.complete`）：est_input 后，
     max_tokens 参数 ← min(原值, ledger − est_input)；下限保底
     （与 provider thinking 下限 4096 对齐），不足即 fail-loud ValueError；
  2. **split 基准**：est_input ≤ ledger − 该调用输出下限（各调用自身需求定）；
  3. **probe 降级为服务端现实校验**：est + 输出参数 > max_model_len → 告警事件；
     **split 基准只依赖 ledger（cfg），与 probe 解耦**——「cfg 未配置且 probe None」
     才回退粗分（LEGACY 契约，审查 D5）。
  覆盖全部 LLM 调用（不只本任务三站）；`estimate + clamp` 逻辑均在
  `llm/budget.py`，base 层只做一次接线。
  单条（折半后单 item）仍超预算 → fail-loud ValueError（title 任务语义不变）。

### Out of Scope

- QA 报告格式/定义 issue 分类（不动 consistency_system 模板文字——
  除因分块说明外零改动；若模板无块级描述需求则完全不动）。
- 正文 translate/review/polish 路线（§17 已契约）。
- R5 双键 translator+extractor 合并（另案，品質契約重）。

## 约束

- 遵守 `prompts-conventions.md` §21 全部契约：SSOT matcher、rowid 快照、
  fail-loud、事件命名同族、1.5 保守估算、批边界只控内容不改结构。
- LLM 输出保护：摘要/命中子集不被截断丢弃；块切分只切**检测面输入**，
  不切 app 产物回填。
- 最小修改；禁为 prompt 模板新增专门测试档（确定性逻辑照常测）。

## 验收标准（可观测）

1. `uv run pytest tests/ -q` 全绿（含 title 任务既有 2024 baseline）；
   `uv run ruff check trans_novel/ tests` 清洁。
2. **实测减量**（真实 `state/那些年_属于我的校园女神_改写/glossary.db`）：
   consistency 全表 408,035 字符 → 按全书摘要命中子集渲染长度实测值落报告，
   并断言每请求 est_input + 输出下限 ≤ 总帐 100,000（且经 base clamp 后
   est + 生效 max_tokens ≤ 探针实测 180,000 窗口）；分块后每块同式断言。
   命中子集占全表比例**仅记录
   信息项**（不设硬百分比线——digest 检测面与标题批量级不同，比例无红绿灯意义）。
3. consistency 分块事件（`consistency_scan_split`，块数>1 时）与 issues 合并：
   **边界章在相邻块重复检出的问题必须 dedup 后合并**（key = (where, type, detail)
   精确三元组，步 0 已按 consistency_system schema 定稿）；fake LLM 多块
   情形逐条断言合并完整且无重复。
4. [LEGACY → Delete，步 0 已证无生产调用] understanding 标题批原验收
   （零命中 byte 相容/子集注入/折半重算）不再执行——`_translate_titles` 整函数删除，
   `tests/test_assemble.py` 无效数量用例改道 `TranslationService.translate_titles`，
   `tests/test_orchestrator.py` 相邻章 digest 断言同删（契约变更，实现报告逐条列）。
5. 端到端手工验收（主上）：`./pipe_p1.sh`（consistency_qa: true）实跑
   QA 阶段不再 400；观察 `consistency_scan_split` / `prompt_budget_probe` 事件。
