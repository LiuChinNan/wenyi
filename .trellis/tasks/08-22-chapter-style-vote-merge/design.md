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
    → extractor 不注入 style brief（译文后运行，仅记录已生成译文 target；杠杆在 vote_merge_term/seed_glossary 已收 book_brief，见 §3.5）
    → 术语 target 贴合语域（经 book_brief 场景信号，非 extractor 注入）
```

## 3. 契约

### 3.1 逐章 schema 扩展
- `chapter_analysis` 新增 6 键：`tone/narration/pacing/register/dialogue_style/rhetoric`（短值，本章绝对观察）。
- `style_note` 保留（相对基准偏差，可空）。
- 幂等标记升级：`_map_chapter_evidence` 的「已有 chapter_analysis → 跳过」改为「已有 chapter_analysis **且含 6 键** → 跳过」；旧分析（缺 6 键）触发重分析（存量迁移）。
- 清洗：6 键走 `_text()`（非标量回退空串），控制字符清空（复用 `_has_control_char`）。

### 3.2 元文本章判定（Q-C 机制）
- **唯一信号**：`src_chars < 1000`（实证：meta 最长 225 chars，叙事最短 4704 chars，间隔清晰）。
- **禁止 `^【` 签名**：实测 15 个叙事章首段全为 `【第一章…】` 标题格式（ch2-6/ch10-19），`^【` 会误杀全部叙事章（Oracle 审查实证）。
- 兜底签名（可选，仅出版字段，不含章节标题括号）：首 3 段命中 `著者|発行|Cover Illustration|電子版発行`。
- 落点：**「叙事资格」为上游唯一事实**——`_is_meta_chapter(ch) -> bool` 单一 helper，`_map_chapter_evidence` todo 构建、`_collect_style_notes`、投票输入、存量 purge 全部只读其结果（SSOT，不做三处局部 if）。
- 存量 purge 范围（非只 staging）：① 清 meta 章 chapter_analysis ② 从 character.json/term.json 移除该章证据 ③ 从 analysis.json terms/sampling_terms 移除**仅元文本证据**的条目 ④ glossary.db 删除「source 不在任一叙事章源文且不在叙事证据」且 `provenance=auto` 的条目（删除清单先展示确认，符合 AGENTS.md 硬门）。
- **purge 形状保全契约（架构审查 #1，已实现缺口）**：`terms` 为 list、`sampling_terms`/`sampling_characters` 为 **dict**。删除必须保持各自形状：
  - list 桶（`terms`）：按元素 `source` 过滤，保留 list。
  - dict 桶（`sampling_terms`/`sampling_characters`）：`for src, val in analysis[bucket].items()` 按 `src` 过滤，**保留 value（含 reading/target/type/note 元资料）**，重组为 dict。
  - **严禁** `analysis[bucket] = [t for t in analysis[bucket] if _keep(t)]` 这类写法作用于 dict 桶——对 dict 迭代得到 key 字串，既不會比對到 `source`、又會把 dict 重寫成 `list[str]`（實證：真實書 `sampling_terms` 為 7-key dict，套用會丟失全部 value 元資料、破壞 SSOT 類型）。实现见 implement §5.1。

### 3.3 投票（1 次 strong，全 6 键 + style_guide）
- 输入 = 逐章 6 键（每章每键值）+ 抽样 6 键（仅 tie-break 权威，不作普通一票）。
- 逐 key 计票：同值多数 → 抽样 tie-break → 信息量最大 → LLM 自由裁决 + 记 conflict。
- 风格值为长文本：exact-match 计票不可靠 → **LLM 辅助聚类计票**（prompt 要求模型先归并同义描述再计多数），抽样值作 tie-break 基准。
- 注：host 侧不做独立计票循环，聚类计票由 LLM 在单次调用内完成（符合降 LLM 成本约束）；host 仅校验返回 schema 白名单。未来若需 host 侧交叉校验可加，非本任务范围（P1#1，Oracle 审查）。
- 同调用输出 `style_guide`（从已投出的 6 键合成 3-6 条要点，D1）。
- **输出类型写死**：6 键 + `style_guide` 均为 string；style_guide 为带 `\n` 的 3-6 条文本（非 JSON list）。`style_conflicts` 固定 schema：`[{"key": "pacing", "values": {"快": 8, "缓": 5}, "resolved": "快", "reason": "多数"}]`。
- **安全边界**：风格无 source 字面命中可做；只守 schema 白名单 + 标量规整 + 控制字符拒绝（复用 `_has_control_char`）。**不设长度上限**（LLM 输出保护契约，llm-output-preservation.md）。
- 失败 → 回退抽样 6 键 + style_guide 保持空（零中断，error-handling.md Agent 契约）。
- conflict 落点：`analysis["style_conflicts"]`（固定 schema 列表，新字段）。

### 3.4 digest 门控
- `analysis["style_digest"]` = hash(逐章 6 键 + 抽样 6 键 + 元文本章排除集合)。
- 证据不变 → 不重投、不 save、analysis.json 逐位元不变。
- 证据变 → 全 6 键重投（不做逐 key 增量 digest，简化）。

### 3.5 glossary 注入（Q-E 新杠杆，修正版：场景注入术语 target 决策点）
- **extractor 不能决定 target**（Oracle 审查实证）：`GlossaryExtractor.extract` 在译文生成**之后**运行（orchestrator.py:2952-2980），强制 target 命中已生成译文（extractor.py:159-164），只能记录译者已做的选择，不能决定 target。**不注入 extractor**。
- **术语 target 真实决策点（都已有场景上下文）**：
  1. `vote_merge_term`（analyzer.py:670）：多章术语投票归并，**已收 `book_brief`**（prompts.py:610-611「【全书风格基准】$book_brief」）→ target 决策已看全书风格/场景。
  2. `seed_glossary`（analyzer.py:220）：target 来自 ANALYZER 分析（strong，读样章，有场景）。
- **真实因果链（本任务零额外成本）**：本任务投票升级书级风格键（register/dialogue_style/tone）→ `style_brief` 变强 → `vote_merge_term` 收到的 `book_brief` 变强 → 术语 target 决策场景感知增强 → glossary.db 译法更贴合场景。
- **实证**：真实书 glossary.db 有 `柊木さん → 柊木小姐`（ok）——校园小说台湾习惯「柊木同学」非「柊木小姐」；dialogue_style 键「稱呼依關係採名字+さん/先生，維持校園等級差」正是场景信号。投票升级这些键后，vote_merge_term 决策 target 时场景感知更强。
- **增强点（可选，低成本）**：`vote_merge_term` prompt 显式加一句「target 须贴合全书语域/称呼习惯（如校园小说称呼用 同学/学长 而非 小姐/女士）」；ANALYZER prompt 同加场景化 target 指引。均为 prompt 文字增强，零额外调用。
- glossary source/target 字面命中校验原样保留（extractor.py:159-164、store.py:296-301）。

### 3.6 兼容 / 迁移
- 旧 chapter_analysis 缺 6 键 → 重分析该章（存量书一次成本）。
- 老 analysis.json 无 style_digest/style_conflicts → 读取容忍缺失。
- `_collect_style_notes` 保留（style_notes 列表维持去重聚合，元文本章噪音因排除消失）。

### 3.7 glossary provenance（架构审查 #2）

- 当前 `glossary` 表仅 `status` 列（ok/provisional），无法区分「自动生成」与「人工确认」条目；purge 仅能删 `provisional`，无法清理 LLM 自动写入的 `ok` 污染（Oracle 审查实证无 provenance 列）。
- **值定义**：
  - `auto` — LLM 管线写入（`seed_glossary` final 或 provisional、`GlossaryExtractor`）。可被 purge 清理。
  - `human` — 人工创建/确认。永不 purge。
  - `unknown` — 既有遗留行（列缺省值）。**安全默认：不被 purge 自动删除**；可另行列为人工确认候选，但不自动清。
- **迁移（向后兼容）**：`glossary` 表 `CREATE TABLE` 增加 `provenance TEXT DEFAULT 'unknown'`；`GlossaryStore` 开启时若列不存在则 `ALTER TABLE glossary ADD COLUMN provenance TEXT DEFAULT 'unknown'`（兼容旧 book 的 glossary.db）。
- **写入点**：
  - `GlossaryTerm` 增加 `provenance: str = "unknown"` 字段。
  - `seed_glossary`：`status="ok" if final else "provisional"` 同时写 `provenance="auto"`（final 与 provisional 皆属自动）。
  - `GlossaryExtractor.extract`：`upsert_term` 写 `provenance="auto"`。
  - 人工 upsert 路径写 `provenance="human"`。
- **purge 第 4 层**：仅删 `provenance='auto'` 且 `_term_kept` 为 False 的条目；`unknown`/`human` 不动。`ok` 不再被复用为「自动」信号。
- 删除清单先展示确认（AGENTS.md 硬门），范围 = `provenance='auto'` 且 source 不在任一叙事章源文且不在叙事证据。

### 3.8 事件日志预设仅中繼資料（架构审查 C，資安）

- 现状：`RunStore.log_event(event, **data)` 把 `**data` 全量写 `events.jsonl`；`_openai_compatible.py:253-264` 把完整 `content`/`reasoning` 塞进 `llm_response`（真实书实测：135 笔、reasoning 共 1,687,480 字元、单笔最大 23,349）。`batch_translated` 另带完整 segment 原文/译文（36,342 字元）。
- 新增 config 开关 `LLMConfig.log_raw_llm_io: bool = False`。
- provider 发 `llm_response` 时：
  - `log_raw_llm_io=False`（默认）→ 仅带 `content_len`/`reasoning_len` 长度中繼資料，**不带** `content`/`reasoning`。
  - `log_raw_llm_io=True` → 带完整 `content`/`reasoning`（debug 用，独立目录/短期保留由使用者自管）。
- `batch_translated` 的 `segments`（原文/译文）为翻译产物本身，仍照常记录（非 LLM 诊断副本），不在本项收敛范围。
- **不违反 LLM 输出保护**：业务结果仍完整落 `analysis`/`chapters`；减少的是诊断副本，非因长度丢弃模型结果。
- state 目录已 gitignored；本项进一步降低本机明文扩散风险（共享账户/备份/日志收集/人工打包场景）。

## 4. Error Matrix

| 条件 | 行为 |
|------|------|
| 投票 LLM 失败 | 回退抽样 6 键，style_guide 保持空，零中断 |
| 元文本章判定误杀真短章 | 内容签名兜底 + 阈值 <1000（40 倍差距，风险极低） |
| 旧分析缺 6 键 | 重分析该章（幂等标记升级） |
| 证据不变 + digest 命中 | 零 LLM、逐位元不变 |
| glossary extractor 失败 | 既有回退（extract 返回空列表）不变 |

## 5. 成本

- 逐章：+6 键输出，cheap tier token 增（15 叙事章，21 章 - 6 meta；实测 21 章中 ch0/1/7/8/9/20 为 meta）。**不预设百分比**——验收记录真实书改造前后 `usage.json` 的 Analyzer/strong/cheap delta。
- 终局：1 次 strong 投票调用（全 6 键 + style_guide），仅 digest 变时。
- glossary：**无新增成本**（已删除 extractor 风格注入，Oracle 审查实证为伪杠杆）。

## 6. Tests Required

- 单元：`_is_meta_chapter`（阈值 + 签名两分支；叙事/元文本章夹具）。
- 单元：投票裁决链（fake_llm：多数/抽样 tie-break/信息量/自由裁决+conflict）；style_guide 合成；失败回退抽样。
- 单元：幂等标记升级（缺 6 键 → 重分析；含 6 键 → 跳过）。
- 单元：extractor prompt 收到 style brief；target 校验不变。
- 集成：真实书重跑 → 6 键投票产出、style_guide 非空、glossary 无元数据术语、digest 稳定逐位元不变。