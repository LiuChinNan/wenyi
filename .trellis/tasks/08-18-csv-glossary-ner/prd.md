# CSV 升 NER SSOT：餵 glossary db pipeline

## Goal

把 `ner_candidates.csv` 餵進 glossary db production pipeline：extractor prompt 的 reviewed 实体清单源从 manual dict 换成 csv（机制 B：csv 直接当实体源），并支持 all / by-chapter 两种 scope。研究见 `research/csv-to-glossary-pipeline.md` + `research/prompt-cache-ner-placement.md`。

## Requirements

- 新增 `read_ner_candidates_csv`（现 0 code reader），读 7 栏 `chapter,segment,occurrence,surface,label,reviewed,extra`。
- `_load_lexical_evidence`（orchestrator.py:451）改从 csv 取 reviewed 实体（机制 B，不经 lexical_evidence 候选池）：
  - `entities_reviewed` = csv rows[reviewed=true] → `{surface, label, occurrence_count=同 surface 行数}`（surface 聚合）
  - `entities_noreview` = csv rows[reviewed=false]
  - `nouns_reviewed` = lexical_evidence nouns（不变，csv 无名词）
  - **scope 选项（主上裁示 A + all/by-chapter）**：新增 `pipeline.ner_scope` 配置，mirror 既有 `glossary_scope` 模式（orchestrator.py:1944 `!= "chapter"` 即全量）：
    - `all`（默认）：全书 csv 行聚合（跨章同 surface 合并，occurrence_count = 全书行数）
    - `chapter`：仅当前章 csv 行聚合（occurrence_count = 本章行数）
  - chapter scope 校验 surface ∈ 章节源文（stale csv 行跳过 + warn，沿用 deterministic gate 哲学）；all scope 跳过校验（extractor deterministic gate 兜底拒捏造）
- `render_nlp_annotations` 不变（形状已满足）。
- `split_lexical_evidence` 签名改吃 csv surfaces（或退役）。
- NER 注入保持 user prompt（`$nlp_annotations`），system prompt 不动（本 task 不做 system 静态化 / Anthropic cache_control）。
- 术语用 repo 既有词：`occurrence`（位置）、`label`（TAG）；不发明「token index」/「tag」。

## Constraints

- manual dict **保留**（apply-nlp/HanLP 用，主上裁示「留者」）；csv 只接管 glossary 管线 reviewed 源。
- csv 不删（仍由 fix-nlp / lexicon --side new 写）。
- system prompt 不修改（缓存前缀稳定性是后续 task 的事）。

## Acceptance Criteria

- [ ] 真书一章跑 extractor：`entities_reviewed` 输出 = csv reviewed=true 行（surface/label/occurrence_count 正确）
- [ ] `ner_scope=all`：全书聚合；`ner_scope=chapter`：仅本章（配置切换后输出相应变化）
- [ ] chapter scope 下 stale csv 行（surface 不在章节源文）跳过并 warn，不注入 prompt
- [ ] `lexicon --side new` 显示不变（noreview 仍显示）
- [ ] manual dict 路径仍工作（apply-nlp/HanLP 不受影响）
- [ ] `uv run ruff check trans_novel/ tests/` 全绿；pytest 全绿（含新增 csv reader / orchestrator scope 测试）

## Notes

- 不做（留待后续 task）：manual dict 删除、apply-nlp 改吃 csv、HanLP dict_tags 变更、csv 加 tokens/tags 列、system prompt 静态化、Anthropic cache_control。
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.