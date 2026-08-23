# PRD：将语用翻译准则并入相关 prompt

## 背景
用户持有一份详尽的「日→台文学翻译语用准则」（37 条机制 + Translation-Loss 检测器），要求并入本项目的翻译 prompt。项目 prompt 体系（`trans_novel/agents/prompts.py`）是**多语言模板**（`$src_label`/`$tgt_label` 占位，`render()` 按 `src` 注入语言默认值）。

用户已选定方案 **B（多语言）**：
- **语言无关原则**（忠实≠逐字、保存语义/语用/文学效果、Translation-Loss 检测器、人物声音/暧昧/反讽/garden-path/否定范围等）**常驻所有相关 prompt**。
- **日语专属机制**（漢字振假名双層、当て字、表記差異、語呂合わせ、方言参与笑点、日式外来语、日中同形词、文化信息、敬語/大丈夫 speech-act 等）**仅在 `src == "ja"` 时注入**。

## 范围
改动文件：`trans_novel/agents/prompts.py`（仅此一处）。

注入目标 prompt（SYSTEM 模板）：
- `TRANSLATOR_SYSTEM`（主翻译）
- `REVIEWER_SYSTEM`（初审）
- `REVIEW_AGENT_SYSTEM`（取证审校）
- `POLISHER_SYSTEM`（润色）
- `POLISHER_EXPAND_SYSTEM`（扩写）
- `POLISHER_DRILL_SYSTEM`（精简）
- `TITLE_TRANSLATOR_SYSTEM`（标题）
- `GLOSSARY_EXTRACTOR_SYSTEM`（抽取术语并给出 target 译法）
- `GLOSSARY_HISTORY_SYSTEM`（校准首次译文实际 target）
- `GLOSSARY_REFINE_SYSTEM`（深度研究并推荐 target 译法）

**不**动：`analyzer*`、`ner_pos*`、`backtranslate*`、`consistency*`、`synopsis*`、`chapter_digest*`、`*_USER` 模板（除非需补占位，否则不加）、`REVIEW_ARBITER_*`/`REVIEW_FIXER_*`（消费审校结论，不重新检测）、`CANONICALIZE_*`/`MERGE_*`/`VOTE_MERGE_*`（仅投票聚合，不提出翻译）。

## 约束（不得违反既有契约）
1. **输出格式契约不变**：translator 仍须输出 `{"translations":[...]}`、reviewer `complete` 协议、polisher `{"polished":[...]}`。准则原文「只输出译文与译注」**不能**直接粘贴；语用思想改写为 system 指令。
2. **缓存契约不变**：system 模板须保持全静态、运行内恒定（`render()` 注入的 `pragmatic`/`ja_pragmatic` 是静态常量，满足）。
3. **不得引入未转义的 `$`**：常量文本内不得含 `$`（Template 会误解析）。
4. **最小修改**：只增不改既有规则语义；新内容以新增条目/段落形式插入，不重写已有规则。

## 验收标准（可观测）
1. `python -c "from trans_novel.agents import prompts as p; print(p.render('translator_system', src='ja'))"` 输出同时含：
   - 常驻标记（如「语用保真」「Translation Loss」）
   - 日语专属标记（如「敵（とも）」或「マンション」或「義理チョコ」）
2. `render('translator_system', src='en')` 含常驻标记，但**不含**日语专属标记（`ja_pragmatic` 为空串）。
3. 对 `reviewer_system`、`review_agent_system`、`polisher_system`、`polisher_expand_system`、`polisher_drill_system`、`title_translator_system` 重复 1/2 校验（src=ja 有 JA 块，src=en 无）。
4. `uv run ruff check trans_novel/agents/prompts.py` 通过。
5. 渲染结果中无残留未替换占位（`$pragmatic`/`$ja_pragmatic` 不应以字面出现；其它既有 `$` 占位由调用方提供，不在此断言）。
6. 既有测试 `uv run pytest` 相关 prompt 用例不回归（若有）。
