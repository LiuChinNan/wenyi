# PRD — 逐章风格键 + MAJOR VOTING 合并回书级 + 风格注入 glossary

## Goal

当前书级风格键（tone/narration/pacing/register/dialogue_style/rhetoric/style_guide）只来自 3 点抽样（strong，首/中/尾各 2800 chars），**完全不看逐章证据**；逐章只产单一 `style_note`（相对基准的偏差），书级 `style_notes` 纯 Python 去重聚合（零 LLM）。目标：把风格证据升级为与角色/术语同级的「逐章结构化 + 书级 MAJOR VOTING」管线，让书级风格键由全章证据投票产生，并让书级风格注入 glossary 术语 target 决策。

## 需求

1. **逐章结构化绝对风格键（A1）**：`analyze_chapter` 输出从单一 `style_note` 扩展为 6 个绝对风格键（tone/narration/pacing/register/dialogue_style/rhetoric，短值——本章实际风格观察）+ 保留 `style_note`（相对基准偏差，可空）。落盘 `chapter_analysis`（与 characters/terms 同级）。
2. **书级 MAJOR VOTING 合并（B）**：终局以逐章 6 键 + 抽样基准为输入，逐 key 投票（多数 → 抽样 tie-break → LLM 裁决 + conflict），产出书级 6 键。**反转 08-21-llm-evidence-merge 锁定决策**「style 主栏位维持抽样 strong SSOT、不做 style 二次 reduce」——逐章 + 投票成为书级风格键新 SSOT。
3. **style_guide 复活（D1）**：投票 merge 时由 LLM 从已投出的 6 键合成 3-6 条要点写入 `style_guide`（修复 19/19 书全空问题）。
4. **元文本章排除（C）**：非叙事章（标题/目录/版权页，实证 src ≤218 chars vs 叙事章 ≥8408 chars）**整章跳过 analyze_chapter**——characters/terms/style 三通道统一排除，不进 chapter_analysis、不进 character.json/term.json 暂存、不参与投票。存量已分析元文本章证据 purge。
5. **双向注入（E）**：
   - book → chapter：既有 book_brief 注入逐章分析（保留）。
   - chapter → book：逐章 6 键投票 merge 回书级（本条需求 2）。
   - **book → glossary（新）**：书级风格键注入 glossary 术语 target 决策——`GlossaryExtractor.extract` prompt 增加风格 brief，术语译名贴合 register/dialogue_style/tone。
6. **digest 门控稳定重跑**：新增 style 证据 digest；证据不变 → 不重跑投票、analysis.json 逐位元不变。

## 验收标准

- [ ] 真实书（`全人類が全_裸...All`）重跑后：`chapter_analysis` 每叙事章含 6 风格键 + style_note；元文本章（ch0/1/7/8/9/20）无 chapter_analysis 且暂存无其证据。
- [ ] `analysis.json` 6 风格键由投票产出（非抽样直抄）；`style_guide` 非空（3-6 条要点）。
- [ ] glossary.db 无 `全裸/ハーレム乱交三昧/鵠（作者）/フランス書院/千代田区/電子版` 等元数据术语（被排除）。
- [ ] GlossaryExtractor prompt 收到风格 brief；术语 target 贴合语域（如「アニ研→動漫社」随 register 决策）。
- [ ] digest 稳定：证据不变重跑 → 零 LLM 投票、analysis.json 逐位元不变。
- [ ] `uv run pytest` + `uv run ruff check .` 全绿。

## Out of Scope

- 逐章增量 style 投票的 cluster 级 digest（简化：证据变 → 全 6 键重投）。
- 非叙事章排除的 epub 结构信号（只用 src 长度 + 内容签名）。
- style_notes 列表格式改造（保留现有去重列表，仅元文本章噪音消失）。
- 翻译 prompt 逐章 style_note 注入（用户确认走书级键 + glossary 注入，不新增逐章翻译注入）。