# 修复 translate_titles 注入全量 glossary 导致 180k 超限

## 问题（已实证）

运行 `./pipe_p1.sh onethree-那些年，属于我的校园女神（改写）.epub`：
40/40 章正文译完后，标题翻译阶段报
`BadRequestError: 400 - maximum context length is 180000 tokens, prompt >= 180001 input tokens`。

## 证据链

1. `state/那些年_属于我的校园女神_改写/events.jsonl` 尾部事件：
   `titles_translation_failed, batch=0, count=40`，error 与上一致。
2. `trans_novel/pipeline/translation.py:1075`（translate_titles）：
   `glossary_text = prompts.render_glossary(glossary.all_terms())` 在批次循环外，
   注入每一批标题 prompt。
3. 实测该书 `glossary.db`：4018 条术语，rendered 后 408,035 字符
   （CJK ≈ 17–20 万 tokens），远超 180k 模型上限。
4. 标题本身被批处理限制在 ≤40 项/≤4000 字符（translation.py:1065），
   体量几乎全来自 glossary 全表。
5. 正文 40 章未失败：`agents/translator.py:143` 注入的是按批命中的
   `glossary_terms` 子集，不是全表。

## 需求

### R1（主修复）

`translate_titles`（`trans_novel/pipeline/translation.py`）不再注入全表：

- 预取一次快照 `terms = glossary.all_terms()`（保鲜存 rowid 序与缓存契约）。
- 每批循环内改用 `GlossaryStore.terms_in(terms, "\n".join(titles))` 取命中子集，
  `prompts.render_glossary(...)` 只渲染该子集。
- 行为对齐既有正文批次注入语义（provisional 跳过、source/alias 匹配）。

### R2（同类注入口风险评估，只评估不强行修）

- `agents/consistency.py:49` 与 `pipeline/understanding.py:1060` 使用
  `terms_active()` 全表渲染。评估其 prompt 体量与触发条件（部分调用是否
  已经天然分批/分章），在 PRD/research 落结论；体量超标且未分批的，列为
  本任务范围或后续任务的明确建议。

### R3（第二轮主上指令 2026-10-23，决策 A：服务端上限为拆分基准）

标题翻译（translate_titles）批次构建尊重**实测请求窗口**，不是 `llm.max_tokens`
（后者是输出帐面，与请求窗口无关——见 Confirmed facts）：

- 预算探测：运行时对 `llm.base_url` 请求一次 `GET /v1/models`
  （Bearer 认证同既有 client；每次 translate_titles 调用探测并缓存即可），
  取 `data[0].max_model_len`（实测本机 vLLM = 180000；与 400 错误中的
  180000 同源）。缺失/不可达 → 记一条 `prompt_budget_probe_failed` 事件并
  抛明确错误（fail loud，不猜测；此时后续 LLM 调用本也必败）。
- 输入预算：`input_budget_tokens = max_model_len − reserve`；
  `reserve` 用该调用实际生效的输出上限（title_translate 路径未显式传
  max_tokens → provider 层取 `cfg.llm.max_tokens` = 100000，
  `openai_compatible.py:179`；实测即可，不要硬编码 100000）。
- 请求体量估算：整批 prompt（system + user = 模板 + 风格/摘要 + 角色块 +
  术语子集 + 待译标题）字符 → token 保守估算，`_PROMPT_CHARS_PER_TOKEN = 1.5`
  （[COMPUTED] 实测 408,035 字符 ≈ 180,001 tokens ⇒ ~2.27 字符/token；
  取 1.5 为保守下界，estimate ≥ 真实值，拆分偏多安全）。
- 拆分算法：沿用既有 40 项/4000 字符粗分 → 每批若预估 tokens 超输入预算且
  批内 >1 项则折半重建（与 10-22-batch-grep-prefix R4「重试拆半」同形态），
  递归至全部达标；单项单批超预算 → 抛带数字上下文的 `ValueError`
  （配置/数据错误，不静默截断）。拆半后重滤术語/角色子集（随半批重算）。
- 純函數化便利測試；拆分只控制批邊界，不改 prompt 內容結構。

### R4（第二轮主上指令：标题批前缀注入角色信息）

标题批 prompt 前缀在术语命中子集之外，追加**按批命中**的角色信息：

- 匹配键 = `char_keys(c, include_target=False)`（`agents/char_index.py:52`，
  source + aliases NFKC，不含 target——与 10-22-batch-grep-prefix OQ1 口径一致，
  禁止另写 matcher）。
- 命中文本 = 该批 titles 的 `"\n".join(...)`（批级 grep；标题批不是滚动正文，
  无跨批前缀缓存收益，取批级最小上下文）。
- 渲染复用 `agents.analyzer.render_character_rich_brief`（`analyzer.py:610`，
  include_note=False）；角色来源 = `analysis.get("characters") or []`
  （同 `translation.py:170` 章 translated 路径）。
- 模板 `TITLE_TRANSLATOR_USER`（`agents/prompts.py:579`）新增可选
  `【标题提及角色檔（rich）】` 列表项（名称与正文注释风格一致即可，实现者按
  prompts.py 既有可选区段自动省略成例落位——參照語用鎖「無資料時區塊省略、
  規則保留」）；零命中的批渲染为空，prompt 结构与现状保持一致。
- 术语命中子集保持 R1 的 `terms_in` 批级匹配（term.source / term.aliases 命中
  才注入——即用户所述 greping 语义，已是现状）。

### R5（第三轮主上指令 2026-10-23：标题批注入逐章摘要）

标题批 prompt 的既有 `【相邻章摘要】$digests` 槽位（`agents/prompts.py:583`，
模板早已存在、system 已声明「与待译标题一一对应」）当前恒为空——补齐：

- 摘要来源：`chapter.meta["source_digest"]`（prepare 预扫阶段
  `synopsizer.digest_chapter` 产物，preparation.py:396-414 组装口径；标题
  阶段**不新增 LLM 调用**，纯消费已落盘章节 meta）。translate_titles 已
  加载全部章节（loaded_chapters），直接从 meta 取。
- 对应关系：digest 与待译标题**一一对应**。章节维度的 pending 项
  （spine 回退章）直接用该章 digest；目录项 pending 项经
  `toc_entry_id` 反查所属章（entry_by_id 已在函数内构建），无对应章（如
  扉页/版权项）→ 空 digest。
- 命中匹配不适用于摘要（摘要按章对位，不做 grep 过滤）；摘要为 LLM 产物，
  依「LLM 输出保护」原则原样传入，不设长度上限、不截断。
- R3 折半拆批时 render 闭包随之重算本批 digests（与术语/角色子集同一
  重算路径）；批边界变化只影响所属关系正确性，不改变摘要内容。
- 全部为空时渲染为空串现状不变（既有 setdefault 行为，byte 相容）。

## 约束

- 不改 glossary store 契约（rowid 序、provisional 过滤、SSOT 键）。
- 不为 prompt 新增专门单测文件；靠既有回归测试守卫
  （orchestration prompt 硬约束）。
- 最小化修改：不顺手工单其它调用点。

## 验收标准（可观测）

1. `uv run pytest tests/ -q` 全绿（尤其 title/glossary 相关既有测试）。
2. `uv run ruff check trans_novel/` 通过。
3. 实测注入体积：对该书术语快照构造 40 条标题批次，断言/打印
   rendered glossary 子集长度 < 20000 字符（可用一次性脚本验证，
   不入库为常驻单测）。
4. 续跑验证：重新执行 `./pipe_p1.sh onethree-那些年，属于我的校园女神（改写）.epub`
   中 translate 环节标题翻译批次不再 400（全书已完成，manual 验证由主上确认）。
