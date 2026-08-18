# 父任务 PRD：NER extra 注解 + 内联 annotated source 喂 LLM

## 目标
让人工 NER 修正（`fix-nlp`）支持 `--extra` 补充注解（全名 / 家族名 / 关联实体等自由文本），
并以**内联** `<X-NER type="$TAG" attr="$EXTRA">TERM</X-NER>` 格式渲染到 `source_annotated`；
再将 `source_annotated`（替代 raw `source`，带回退）喂给 analyzer / summarizer / translator，
使 LLM 在实体**出现位置**看到类型与补充语义。

> 为何必须内联（非并行块）：`extra` 含前后语义/位置需求（如「家族名，关联波多江秀一」），
> 并行 index 块丢失共现语境，故走 B（内联注入 source 槽）。

## 范围
- **F1** `fix-nlp-extra-format`：`--extra` 选项 + manual dict / `ner_candidates.csv` 存储 + `<X-NER>` 渲染 + XML 转义。
- **F2** `llm-consume-annotated-source`：analyzer/summarizer/translator 三处 source 槽改 inline + T09 抑制 + 输出剥离。

## 非目标（YAGNI）
- 不构建实体图谱 / 结构化关系解析（`extra` 保持自由文本）。
- 不改 glossary extractor 的 T09 通道（用户未点名）。
- 不迁移旧 chapter.json 的 `<TAG>` 格式（重跑 `apply-nlp` 自然覆盖）。

## 跨子任务验收（端到端）
1. `fix-nlp --idx ... --to 波多江秀一 --tag PERSON:MALE --extra "full name"` → `apply-nlp`
   → 该段 `source_annotated` 含 `<X-NER type="PERSON:MALE" attr="full name">波多江秀一</X-NER>`。
2. 翻译该章：translator 收到 annotated source（inline 模式），输出**纯中文无 `<X-NER>`**，
   且译文体现 extra 语义（如将 波多江秀一 识别为完整人名）。
3. 未修正段 / 无 extra 的段：退回 raw `source`，T09 块正常，行为不退化。
4. `uv run pytest` 全绿；`uv run ruff check .` 全绿。
