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
  - src_chars < 1000 → meta（主信号）；
  - 或首 3 段命中 `著者|発行|Cover Illustration|電子版発行|^【` 签名。
- `_map_chapter_evidence` todo 构建（:1308-1318）：meta 章跳过（不 analyze、不暂存、不 digest）。
- `_collect_style_notes`（:1674）：跳过 meta 章。
- 投票输入构建：跳过 meta 章。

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

## Step 4：glossary 注入

- `extractor.py` `extract`（:129-151）：user prompt 增 `style` 参数（【全书风格基准】块）。
- `prompts.py` `GLOSSARY_EXTRACTOR_USER`（:648-659）：增 `$style` 块 + 一句「术语 target 须贴合全书语域/对话风格」。
- `orchestrator.py` `_extract_batch_glossary`（:2952-2980）：调用前从 store 读 analysis → `style_brief` 传入 extract_and_store → extract。
- `extract_and_store`（extractor.py:262）签名扩展透传 style。

## Step 5：存量 purge + 迁移

- `_map_chapter_evidence` 迁移逻辑：旧 chapter_analysis 缺 6 键 → 重分析（幂等标记升级自然触发）。
- 元文本章存量证据 purge：检测 meta 章 → 从 character.json/term.json 移除该章证据 + 清空 chapter_analysis（digest 变 → 受影响 source 重 merge）。
- 真实书验证：重跑 `_build_understanding` 路径。

## Step 6：测试 + 验证

- 新增 `tests/test_style_vote.py`：meta 判定两分支；投票四分支（fake_llm）；style_guide 合成；幂等标记升级；digest 稳定；extractor style 注入。
- 验证命令：
  - `uv run pytest tests/test_style_vote.py tests/test_orchestrator.py tests/test_glossary_agents.py tests/test_evidence_merge.py`
  - `uv run ruff check .`
  - `uv run pre-commit run --all-files`（若配置）
- 真实书冒烟：对 `全人類...All` 跑预扫路径，检查 chapter_analysis 6 键 + analysis.json 投票产出 + glossary 无元数据术语。

## 回滚点

- Step 1-3 各自独立可回退（digest 门控保证幂等）。
- 存量迁移前备份 state 目录（`cp -r` 或 git stash 未跟踪文件）。