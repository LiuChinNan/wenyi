# 研究：CSV → glossary db production pipeline（2026-08-18）

> 主上要求：第一性原則 + 對抗性審查 + geju/goudi 框架，重新研究「怎麼把 ner_candidates.csv 餵進 glossary db production pipeline」。
> 背景：主上裁示「拿掉 nlp_dict.manual.json（其 info 與 csv 重覆）；csv 內 chapter,segment,occurrence 就是 token index，label 就是 TAG；repo 術語要一致」。apply-nlp surface-replace 渲染保留（manual dict 暫留，供 apply-nlp/HanLP 用）。

## 1. 現行鏈（實證）

```
fix-nlp / lexicon --side new
   │ 寫入
   ▼
ner_candidates.csv（7 欄: chapter,segment,occurrence,surface,label,reviewed,extra）← 0 code readers（cli.py:322-336, 1375, 1481）
   │
   └── csv 目前完全沒進 production pipeline

manual dict（nlp_dict.manual.json, ner: tokens/tags/surface/label/extra/occurrences）
   │
   ▼
_load_lexical_evidence（orchestrator.py:451-483）
   │  split_lexical_evidence(lexical_evidence, manual.get("ner")) → reviewed = surface ∈ manual dict surfaces（ledger.py:540-588）
   ▼
{entities_reviewed, entities_noreview, nouns_reviewed, nouns_noreview}
   │  extractor 只吃 *_reviewed（extractor.py:39-43）
   ▼
render_nlp_annotations（extractor.py:34-76）→ 渲染「命名实体（源文）：surface/label(occurrence_count)」
   │
   ▼
extract_and_store（orchestrator.py:1895-1906, 1956-1989）→ LLM 抽取 → validate_term_claim → upsert glossary.db
```

**关键事实**：
- glossary.db 由 **LLM extractor** 生产（非 csv 直接灌入）；csv/manual dict 只是 **extractor prompt 的上下文**（reviewed 实体清单）。
- extractor prompt 只需要 `{surface, label, occurrence_count}` 形状（extractor.py:62-69）。
- csv 的 `occurrence`（段内位置）≠ lexical_evidence 的 `occurrence_count`（章聚合次数）。
- csv 的 `reviewed` 旗標 = fix-nlp 写 true / lexicon --side new 写 false。
- csv 无 nouns 通道（nouns 由 analyzer 提供）。

## 2. 第一性原則

生产管线的本质需求：**「人工确认的实体清单 → extractor prompt 上下文 → LLM 抽术语 → glossary.db」**。
现清单源 = manual dict；目标 = csv。csv 已有 surface/label/chapter/segment/occurrence/reviewed——**形状上完全够渲染 entities_reviewed**，不需要 lexical_evidence 当候选池。

## 3. 對抗性審查（两个候选机制）

**机制 A：csv surfaces 当 filter**（`split_lexical_evidence(lexical_evidence, csv_surfaces)`）
- ❌ **staleness trap**：analyzer 重跑（dict_identity 变，T06 契约）→ sidecar retokenize → lexical_evidence 变 → csv surface 失配 → **reviewed 实体静默从 prompt 消失**。用户维护的清单被 analyzer 变更否决，错。

**机制 B：csv 直接当实体源**（csv rows → entities_reviewed，不经 lexical_evidence）
- ✅ csv = 权威；用户 curation 恒胜
- 需补：`occurrence_count` = 该章同 surface csv 行数（聚合）；nouns 仍走 analyzer（csv 无名词）
- 需校验：surface 须在章节源文出现（stale csv 行跳过 + warn，沿用 deterministic gate 哲学）
- ⚠️ reviewed 旗標保留（区分 fix-nlp 确认 vs lexicon 候选）

**结论：机制 B。**

## 4. geju（格局）

csv 不止喂 glossary——**csv 升为「实体清单 SSOT」**：glossary 管线（本任务）+ 最终 apply-nlp 渲染都吃 csv → manual dict 整个可删。但分两步落地，别一次炸。

## 5. goudi（落地，最小第一步）

```
新增 read_ner_candidates_csv（csv reader，现 0 reader）
   ▼
_load_lexical_evidence（orchestrator.py:451）改：
   ├─ entities_reviewed = csv rows[chapter, reviewed=true] → {surface, label, occurrence_count=同surface行数}
   ├─ entities_noreview = csv rows[chapter, reviewed=false]
   ├─ nouns_reviewed   = lexical_evidence nouns（不变，csv 无名词）
   └─ 校验 surface ∈ 章节源文（stale 跳过 + warn）
   ▼
render_nlp_annotations 不变（形状已满足）
```

- manual dict **保留**（apply-nlp/HanLP 用，主上裁示「留者」）；csv 只接管 glossary 管线 reviewed 源。两源共存，manual dict 删除留待后续 task。
- `split_lexical_evidence` 签名改吃 csv surfaces（或退役）。
- **验证**：真书一章跑 extractor，对比 entities_reviewed 输出 = csv 行；`lexicon --side new` 显示不变。

## 6. 术语（repo 既有词，不发明）

csv 列 `chapter`/`segment`/`occurrence`(位置)/`surface`/`label`(TAG)/`extra`——就叫 `occurrence` 和 `label`（勿用「token index」/「tag」）。

## 7. 待决

1. 机制 B 是否采纳（本研究报告推荐 B）
2. manual dict 删除时机（留待 apply-nlp 改吃 csv 后的后续 task）