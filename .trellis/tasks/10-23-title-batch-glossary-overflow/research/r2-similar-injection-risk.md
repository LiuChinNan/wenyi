# R2 评估：其它全量术语注入点（assess-only，2026-10-23）

> 任务 `10-23-title-batch-glossary-overflow` R2：评估（不修）。两处全量 `terms_active()` 注入点，
> 结论：同属"全量术语表进 prompt"的 400 上下文溢出风险家族；建议以独立后续任务用
> 本任务 R1（`terms_in` 子集）+ R3（探针预算 + 分批）模式处理。

## 实测基线（真实语料：`state/那些年_属于我的校园女神_改写/glossary.db`）

- 术语表：4018 行（`ok` 3784 + `conflict` 234，无 `retired`）→ `terms_active()` = 4018 条。
- `prompts.render_glossary(terms_active())` 实测渲染 **408,035 字符**。
- 按 `estimate_prompt_tokens`（`trans_novel/pipeline/translation.py:124`，`ceil(chars / 1.5)`）= **272,024 估算 token**。
- 输入预算（探针实测 `max_model_len=180000` − `llm.max_tokens=100000` 输出保留）= **80,000**。
- 结论：全量表 ≈ 预算的 **3.4 倍**。任何把全量术语表放进单次 LLM 提示词的调用，在本语料下都会触发
  服务端 400（"maximum context length is 180000"）——与本次标题批溢出的失败类别相同。

## 注入点 1：`trans_novel/agents/consistency.py:49`（ConsistencyChecker.check）

- **代码**：`check()` 用 `prompts.render_glossary(glossary.terms_active())` 拼全量术语表进 user prompt
  （`【专有名词对照表】` 段，`consistency.py:48-52`），tier=`cheap`，输出 `{"issues":[...]}`。
- **触发条件**：`pipeline.consistency_qa`（`config.yaml:67`，默认 `false`；`config.py:78/199` 默认 `False`；
  CLI 覆盖 `cli.py:1227`）。调用链：`orchestrator.py:219/430` → `ReviewService.run_consistency_qa`
  （`review_workflow.py:693`）→ `ConsistencyChecker.check`。
- **风险**：开关打开时，单次 cheap 调用 = 408K 字符术语表 + 各章摘要（每章首尾段截断 600 字符，
  `_chapter_digests`，37 章 ≈ 22K 字符）+ issues JSON 输出 → 估算输入 ≈ 272K token ≫ 80K 预算。
  即：`consistency_qa: true` 在本语料下大概率 400 失败（与标题批 400 同族）。
- **缓解**：`check` 的用途是扫"术语译法漂移"，真正被扫描的文本是 `digests`（各章译文摘要）；
  按 R1 模式，只需 `glossary.terms_in(terms_active(), digests)` 子集（只保留摘要中出现的术语），
  即可把 272K 估算 token 压到与摘要命中的小集合（参照标题批 136 条子集 = 15,405 字符的实测比例）。

## 注入点 2：`trans_novel/pipeline/understanding.py:1060`（`_translate_titles`）

- **代码**：`UnderstandingService._translate_titles`（定义 `understanding.py:831`）对标题/目录翻译使用
  同一 `TITLE_TRANSLATOR_USER` 模板，**全量** `render_glossary(terms_active())`（line 1060），
  且沿用旧式粗分批（40 条 / 4000 字符，lines 1044-1057），无 R3 探针/预算切分逻辑。
- **触发条件**：测试面向入口（"独立维护入口"，`understanding.py:11` 模块 docstring）；测试调用点
  `tests/test_assemble.py:1166`、`tests/test_orchestrator.py:2181`。生产流水线的标题翻译走
  `TranslationService.translate_titles`（`translation.py:336`，本任务已修）。
- **风险**：若该入口在 4018 条术语语料上运行：每批 prompt = 408K 字符全量表 + 40 标题 + 相邻章摘要，
  估算输入 ≈ 272K token ≫ 80K 预算 → 同一 400 失败类别。
- **缓解**：直接复用 R1（`terms_in` 子集）+ R3（探针 + 预算切分）；`understanding.py` 版没有探针/切分，
  需与 `translation.py` 的 `_split_title_batch`/`_probe_server_window` 共用（避免复制两份实现，
  建议抽共享 helper，或从 `translation.py` 导入——具体抽法留待后续任务）。

## 结论（assess-only）

1. 两处都属于"全量术语表进 prompt"风险家族，在本语料下实测超出输入预算 3.4 倍，属同一 400 失败类别。
2. `consistency_qa` 默认关闭（`config.yaml:67: false`）→ 注入点 1 当前不触发；一旦主上打开开关才暴露。
   注入点 2 是测试面向/独立维护入口，生产路径已由本任务 R1+R3+R4 覆盖。
3. **建议（后续任务，不在本任务修）**：
   - 把 `consistency.py` 的 `terms_active()` 换成 `terms_in(terms_active(), digests)` 子集（R1 模式）。
   - 给 `understanding.py:_translate_titles` 补 R3 探针 + 预算切分 + R1 子集；共享 helper 避免复制。
   - 遵循最小修改原则：本任务不动这两处，只记录结论；实际修复另开任务（含验收：
     `consistency_qa: true` 跑通 + 标题批 400 复现/消除对照）。
