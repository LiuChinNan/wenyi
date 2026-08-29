# Implement — 逐章风格键 + MAJOR VOTING + glossary 注入

## 顺序

1. **逐章 schema 扩展**（prompts.py + analyzer.py + orchestrator.py）
2. **元文本章判定 + 排除**（orchestrator.py）
3. **终局投票 merge**（analyzer.py + orchestrator.py + prompts.py）
4. **glossary 注入**（extractor.py + orchestrator.py）
5. **存量 purge + 迁移**
6. **测试 + 验证**

## Step 1：逐章 schema 扩展

- `prompts.py` `ANALYZER_CHAPTER_SYSTEM`（:446-460）：JSON 增 6 键（tone/narration/pacing/register/dialogue_style/rhetoric，说明「本章**绝对**风格观察，短值」）+ style_note 保留（偏差）。
- `analyzer.py` `analyze_chapter`（:280-310）：输出 6 键走 `_text()` + 控制字符清空；`normalize_chapter_evidence` 白名单增 6 键。
- `orchestrator.py` `_map_chapter_evidence`（:1333-1340）：`chapter_analysis` 落盘增 6 键；幂等标记升级——「已有 chapter_analysis 且含 6 键 → 跳过」。
- 新增 `_STYLE_KEYS = ("tone","narration","pacing","register","dialogue_style","rhetoric")`（analyzer.py 或 orchestrator.py 共享常量）。

## Step 2：元文本章判定 + 排除

- 新增 `_is_meta_chapter(ch: Chapter) -> bool`（orchestrator.py 静态方法）：
  - `src_chars < 1000` → meta（主信号，实证 meta ≤225 / 叙事 ≥4704）；
  - 兜底签名仅出版字段：首 3 段命中 `著者|発行|Cover Illustration|電子版発行`。
  - **禁止 `^【` 签名**（实测 15 叙事章首段全为 `【…】` 标题格式，Oracle 审查实证会误杀全部）。
- `_map_chapter_evidence` todo 构建（:1308-1318）：meta 章跳过（不 analyze、不暂存、不 digest）。
- `_collect_style_notes`（:1674）：跳过 meta 章。
- 投票输入构建：跳过 meta 章。
- **叙事资格为上游唯一事实**：所有消费者只读 `_is_meta_chapter` 结果（SSOT，不做三处局部 if）。

## Step 3：终局投票 merge

- `analyzer.py` 新增 `vote_merge_style(chapter_values: dict[str, list[str]], sampling: dict, book_brief: str) -> dict`：
  - 输入 = 逐章 6 键值列表 + 抽样 6 键（tie-break 权威）+ book_brief。
  - 1 次 strong 调用：逐 key 归并同义描述计多数 → 抽样 tie-break → LLM 裁决 + conflict；同调用合成 style_guide。
  - 失败 → 回退抽样 6 键 + style_guide 空。
- `prompts.py` 新增 `VOTE_STYLE_SYSTEM/USER`（复用 merge 身份片段 + 投票语义）。
- `orchestrator.py` `_finalize_bible`（:1861 附近）扩展：
  - 构建 style_evidence_digest（hash 逐章 6 键 + 抽样 6 键 + meta 排除集合）→ `analysis["style_digest"]`。
  - digest 变 → 调 vote_merge_style → 覆写 6 键 + style_guide + style_conflicts + save。
  - digest 命中 → 不重投、不 save。
- `_collect_style_notes` 保留（style_notes 列表维持去重聚合）。

## Step 4：book → glossary 场景注入（修正：注入术语 target 决策点，非 extractor）

- **不做** extractor 风格注入（Oracle 审查实证）：extractor 在译文生成后运行（orchestrator.py:2952-2980），强制 target 命中已生成译文（extractor.py:159-164），只能记录不能决定 target。不修改 extractor.py / GLOSSARY_EXTRACTOR_USER / _extract_batch_glossary。
- **术语 target 真实决策点**：`vote_merge_term`（analyzer.py:670，已收 book_brief）+ `seed_glossary`（target 来自读样章的分析）。
- **零额外成本因果链**：本任务投票升级书级风格键 → `style_brief` 变强 → `vote_merge_term` 的 book_brief 变强 → 术语 target 决策场景感知增强。实证：glossary.db `柊木さん → 柊木小姐`——投票升级 dialogue_style/register 后，决策场景感知更强。
- **prompt 增强（可选，低成本）**：
  - `vote_merge_term` prompt（prompts.py:589-628）加一句「target 须贴合全书语域/称呼习惯（如校园小说称呼用 同学/学长 而非 小姐/女士）」。
  - ANALYZER prompt（prompts.py:415-440）同加场景化 target 指引。
  - 均为 prompt 文字增强，零额外调用。
- 验证：确认 `vote_merge_term` 调用点（orchestrator.py:1993-1998）已传 book_brief；投票升级后 book_brief 含更丰富的 register/dialogue_style 场景信号。

## Step 5：存量 purge + 迁移（范围扩展）

- `_map_chapter_evidence` 迁移逻辑：旧 chapter_analysis 缺 6 键 → 重分析（幂等标记升级自然触发）。

### 5.1 purge 形状保全（架构审查 #1）

- `_plan_meta_purge` 第 3 层（analysis terms/sampling_terms）：当前 `for t in analysis.get(bucket, []) or []: src = t.get("source") if isinstance(t, dict) else None` 对 dict 桶会得到 key 字串 → `src=None` → 永不比對。改为按桶形状分流：
  - list 桶（`terms`）：`for t in analysis.get(bucket, []) or []: src = t.get("source") if isinstance(t, dict) else None`。
  - dict 桶（`sampling_terms`/`sampling_characters`）：`for src, val in (analysis.get(bucket) or {}).items(): ...`（val 为含元资料的 dict，`src` 即 key）。
- `purge_meta_evidence` 第 3 层重写（**严禁 list-comprehension 改写 dict**）：
  - list 桶：`analysis[bucket] = [t for t in analysis.get(bucket, []) if _keep(t)]`。
  - dict 桶：`analysis[bucket] = {src: val for src, val in (analysis.get(bucket) or {}).items() if _keep(src)}`（保留 value 元资料）。
  - 统一 `_keep(src)` 谓词（src 为 source 字串）。
- 真实书验证：`sampling_terms` 仍为 7-key dict、value 完整；`sampling_characters` 仍为 4-key dict。

### 5.2 glossary provenance（架构审查 #2）

- `store.py`：`_CREATE_GLOSSARY_TABLE` 增加 `provenance TEXT DEFAULT 'unknown'`；`GlossaryStore.__init__` 开启后若列不存在则 `ALTER TABLE glossary ADD COLUMN provenance TEXT DEFAULT 'unknown'`（兼容旧 book）。
- `GlossaryTerm` dataclass 增加 `provenance: str = "unknown"`；`upsert_term` 写入该列（默认 `unknown`，调用方显式传 `auto`/`human`）。
- `analyzer.py` `seed_glossary`：`upsert_term(..., provenance="auto")`（final 与 provisional 皆 `auto`）。
- `extractor.py` `extract`：`upsert_term(..., provenance="auto")`。
- purge 第 4 层：`for term in glossary.all_terms(): if term.provenance != "auto": continue; if not _term_kept(term.source, ...): glossary_delete.append(term.source)`（不再用 `status=="provisional"` 判据）。
- 既有 `ok`（provenance 缺省 `unknown`）不被误删；legacy 候选可另列但不自动清。

### 5.3 真实书验证

- 元文本章存量 purge（非只 staging，四层）：
  1. 清 meta 章 chapter_analysis；
  2. 从 character.json/term.json 移除该章证据；
  3. 从 analysis.json 按桶形状保全移除**仅元文本证据**的条目（见 5.1）；
  4. glossary.db 删除 `provenance=auto` 且「source 不在任一叙事章源文且不在叙事证据」的条目——**删除清单先展示确认**（AGENTS.md 硬门）。实测纯元文本术语：フランス書院/千代田区/電子版/鵠/全人類/ハーレム乱交三昧/睦月堂（叙事源文零命中）；**`全裸` 必须保留**（命中全部 15 叙事章）。
- 真实书验证：重跑 `_build_understanding` 路径，确认 `sampling_terms`/`sampling_characters` 形状不变、glossary 仅删 auto 污染。

## Step 7：events 预设仅中繼資料（架构审查 C，資安）

- `config.py` `LLMConfig` 增加 `log_raw_llm_io: bool = False`。
- `_openai_compatible.py` `_call()` 发 `llm_response` 时：
  - `self.cfg.log_raw_llm_io` 为 False → 仅传 `content_len`/`reasoning_len`，**不传** `content`/`reasoning`。
  - 为 True → 传完整 `content`/`reasoning`（debug）。
- `batch_translated` 的 `segments` 维持原样（翻译产物，非 LLM 诊断副本）。
- 验证：默认配置下 `events.jsonl` 的 `llm_response` 无 `content`/`reasoning` 栏位；开启开关后恢复。

## Step 6：测试 + 验证

- 新增 `tests/test_style_vote.py`：
  - meta 判定：`ch2`（15639 字、首段 `【第一章…】`）必须保留；`ch7`（225 字、出版信息）必须排除；**`^【` 不得作签名**（15 叙事章全以 `【` 开头）。
  - 投票四分支（fake_llm）：多数/抽样 tie-break/信息量/自由裁决+conflict；style_guide 合成（string 3-6 条）；失败回退抽样。
  - 幂等标记升级：缺 6 键 → 重分析；含 6 键 → 跳过。
  - digest 稳定：证据不变 → 逐位元不变、零 LLM。
  - 谓词验收：`全裸` 保留（叙事命中）；フランス書院/千代田区/電子版/鵠/全人類/ハーレム乱交三昧/睦月堂 从 analysis.json + glossary.db 消失。
  - **purge 形状保全（#1）**：fixture 的 `analysis.json` 含 `sampling_terms`/`sampling_characters` 为 dict；调用 `purge_meta_evidence(confirmed=True)` 后断言二者仍为 dict、key 数不变、value 元资料（reading/target/type/note）完整；不得出现 `list[str]`。对照旧 list-comprehension 写法会破坏的回归测试。
  - **glossary provenance（#2）**：`seed_glossary(final=True)` 后 `all_terms()` 的 `provenance=='auto'`；手工 `upsert_term(provenance="human")` 后 purge 第 4 层不删该 human 条；`provenance='auto'` 且不满足叙事谓词者被删；遗留 `unknown` 行不被删。旧 book glossary.db（无 provenance 列）开启时自动 `ALTER` 加列不报错。
  - **events 中繼資料（#C）**：默认 `log_raw_llm_io=False` 下，provider 发的 `llm_response` 事件不含 `content`/`reasoning` 栏位（仅 `content_len`/`reasoning_len`）；`config.log_raw_llm_io=True` 时含完整内容。
- 验证命令：
  - `uv run pytest tests/test_style_vote.py tests/test_orchestrator.py tests/test_glossary_agents.py tests/test_evidence_merge.py`
  - `uv run ruff check .`
  - `uv run pre-commit run --all-files`（若配置）
- 真实书冒烟：对 `全人類...All` 跑预扫路径，检查 chapter_analysis 6 键 + analysis.json 投票产出 + glossary 谓词验收 + `usage.json` token delta 记录。

## 回滚点

- Step 1-3 各自独立可回退（digest 门控保证幂等）。
- 存量迁移前备份 state 目录（`cp -r` 或 git stash 未跟踪文件）；glossary 删除清单先展示确认。