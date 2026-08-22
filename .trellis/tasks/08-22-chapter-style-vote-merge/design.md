# Design — 逐章风格键 + MAJOR VOTING + glossary 注入

## 1. 背景实证

- 书级风格键（tone/narration/pacing/register/dialogue_style/rhetoric）只来自 `_sample_text` 3 点抽样（首/中/尾各 2800 chars）→ `Analyzer.analyze`（strong）→ `save_analysis`（orchestrator.py:820-824）。逐章证据**不回写**这些键。
- `style_guide` 19/19 书全空（prompts.py:424 定义但模型视其与 6 细分键冗余 → 留空；analyzer.py:205-215 只 `_text()` 无回填）。
- 逐章只产 `style_note`（偏差，free text）；书级 `_collect_style_notes`（orchestrator.py:1674）纯 Python 去重。
- 元文本章（实证 `全人類...All`）：ch0/1/7/8/9/20 src ≤218 chars（标题/目录/版权页），叙事章 ≥8408 chars（40 倍差距）。元文本章贡献出版元数据术语（全裸/ハーレム乱交三昧/鵠（作者）/フランス書院/千代田区/電子版）污染 glossary。
- glossary 术语 target 决策点：`seed_glossary`（analyzer.py:220，纯 Python upsert）与 `GlossaryExtractor.extract`（extractor.py:129，fast tier，prompt 无风格上下文）。

## 2. 目标数据流

```
逐章 map（_map_chapter_evidence，循序）:
  ┌─ 元文本章判定（src 长度 <1000 或内容签名）→ 整章跳过 analyze_chapter
  │    （零 LLM、零证据；characters/terms/style 三通道统一排除）
  └─ 叙事章: analyze_chapter(book_brief + known_context) → chapter_analysis
       {characters[], terms[], style_note,
        tone/narration/pacing/register/dialogue_style/rhetoric}  ← 6 新键
       → save_chapter + character.json/term.json 暂存（不变）
       → 逐章后 _incremental_reconcile（不变）

终局（_finalize_bible 扩展）:
  逐章 6 键 + 抽样 6 键 → style_evidence_digest
    ├─ digest 命中 → 不重投，analysis.json 逐位元不变
    └─ digest 变 → 1 次 strong 投票调用（逐 key 计票）:
         逐 key: 多数 → 抽样 tie-break → 信息量最大 → LLM 自由裁决 + conflict
         同调用合成 style_guide（3-6 条要点，D1）
       → 覆写 analysis[6 键] + analysis["style_guide"] + style_digest

glossary 注入（翻译期）:
  _extract_batch_glossary → extractor.extract_and_store
    → extract() prompt 注入 style brief（register/dialogue_style/tone）
    → 术语 target 贴合语域
```

## 3. 契约

### 3.1 逐章 schema 扩展
- `chapter_analysis` 新增 6 键：`tone/narration/pacing/register/dialogue_style/rhetoric`（短值，本章绝对观察）。
- `style_note` 保留（相对基准偏差，可空）。
- 幂等标记升级：`_map_chapter_evidence` 的「已有 chapter_analysis → 跳过」改为「已有 chapter_analysis **且含 6 键** → 跳过」；旧分析（缺 6 键）触发重分析（存量迁移）。
- 清洗：6 键走 `_text()`（非标量回退空串），控制字符清空（复用 `_has_control_char`）。

### 3.2 元文本章判定（Q-C 机制）
- 主信号：`src_chars < 1000`（实证 40 倍差距，阈值安全）。
- 兜底签名：首 3 段命中 `著者|発行|Cover Illustration|電子版発行|^【`（标题列表模式）。
- 落点：`_map_chapter_evidence` todo 构建时判定 → 跳过 analyze_chapter；`_collect_style_notes` 与投票输入同样跳过（统一 helper `_is_meta_chapter(ch) -> bool`）。
- 存量 purge：已分析的元文本章 → 从 character.json/term.json 暂存移除该章证据 + 清空 chapter_analysis + 触发受影响 source 重 merge（digest 门控自然处理）。

### 3.3 投票（1 次 strong，全 6 键 + style_guide）
- 输入 = 逐章 6 键（每章每键值）+ 抽样 6 键（仅 tie-break 权威，不作普通一票）。
- 逐 key 计票：同值多数 → 抽样 tie-break → 信息量最大 → LLM 自由裁决 + 记 conflict。
- 风格值为长文本：exact-match 计票不可靠 → **LLM 辅助聚类计票**（prompt 要求模型先归并同义描述再计多数），抽样值作 tie-break 基准。
- 同调用输出 `style_guide`（从已投出的 6 键合成 3-6 条要点，D1）。
- 失败 → 回退抽样 6 键 + style_guide 保持空（零中断，error-handling.md Agent 契约）。
- conflict 落点：`analysis["style_conflicts"]`（列表，新字段，与 characters conflicts 同风格）。

### 3.4 digest 门控
- `analysis["style_digest"]` = hash(逐章 6 键 + 抽样 6 键 + 元文本章排除集合)。
- 证据不变 → 不重投、不 save、analysis.json 逐位元不变。
- 证据变 → 全 6 键重投（不做逐 key 增量 digest，简化）。

### 3.5 glossary 注入（Q-E 新杠杆）
- `GlossaryExtractor.extract` user prompt 新增【全书风格基准】块（style_brief 的 register/dialogue_style/tone 子集或全量）。
- 注入点：`_extract_batch_glossary`（orchestrator.py:2952）调用 `extract_and_store` 前，从 store 读 analysis → style brief 传入 extractor。
- 契约：术语 target 须贴合语域（如「アニ研→動漫社 vs 動畫研究社」由 register 决定）；source/target 字面命中校验不变（extractor.py:161-164 保留）。
- `seed_glossary` 不动（纯 Python upsert，target 来自已带书级上下文的分析）。

### 3.6 兼容 / 迁移
- 旧 chapter_analysis 缺 6 键 → 重分析该章（存量书一次成本）。
- 老 analysis.json 无 style_digest/style_conflicts → 读取容忍缺失。
- `_collect_style_notes` 保留（style_notes 列表维持去重聚合，元文本章噪音因排除消失）。

## 4. Error Matrix

| 条件 | 行为 |
|------|------|
| 投票 LLM 失败 | 回退抽样 6 键，style_guide 保持空，零中断 |
| 元文本章判定误杀真短章 | 内容签名兜底 + 阈值 <1000（40 倍差距，风险极低） |
| 旧分析缺 6 键 | 重分析该章（幂等标记升级） |
| 证据不变 + digest 命中 | 零 LLM、逐位元不变 |
| glossary extractor 失败 | 既有回退（extract 返回空列表）不变 |

## 5. 成本

- 逐章：+6 键输出，cheap tier token 增 ~15-20%（16 叙事章）。
- 终局：1 次 strong 投票调用（全 6 键 + style_guide），仅 digest 变时。
- glossary：fast tier prompt 增 style brief 块，可忽略。

## 6. Tests Required

- 单元：`_is_meta_chapter`（阈值 + 签名两分支；叙事/元文本章夹具）。
- 单元：投票裁决链（fake_llm：多数/抽样 tie-break/信息量/自由裁决+conflict）；style_guide 合成；失败回退抽样。
- 单元：幂等标记升级（缺 6 键 → 重分析；含 6 键 → 跳过）。
- 单元：extractor prompt 收到 style brief；target 校验不变。
- 集成：真实书重跑 → 6 键投票产出、style_guide 非空、glossary 无元数据术语、digest 稳定逐位元不变。