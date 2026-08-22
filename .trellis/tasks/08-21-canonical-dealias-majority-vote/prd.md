# canonical de-alias + majority-vote merge

## Goal

逐章证据归并回 book-scope bible 前,先 **canonical de-alias**(多源名字归一),再 **MAJOR VOTING**(全字段逐 key 计票 + LLM 裁决)合成 rich 条目。canonical 统一**实体身份**,作用于 `analysis.json`(bible 展示 + known_context)与 `glossary.db`(合并条目 + aliases 同步 + conflict)。LLM auto 全流程(个人工具):尽量正确下减少 LLM 开销,仅用户喜欢的书才手动 review。

## Background(实证,真实书 `全人類が全_裸...All`)

- `_reconcile_bible`(orchestrator.py:1470-1586)按 raw source 分组证据 → per-source digest → per-source `merge_character_bible`(analyzer.py:312,`_prefer_known`,无投票)。`_CHARACTER_FIELDS`(analyzer.py:24)无 aliases 字段。
- 真实书 25 条角色条目,实际 ~8 角色(波多江/俺/波多江秀一/秀一;与野/与野莉々子/莉々子/莉々子ちゃん;大海渡女史/幸代/幸代教授;柊木/柊木さん/静音/静音さん;羽根田/羽根田先生)。
- 同一 source 跨章真实冲突(投票有真实价值):与野 8 章 5 种 target/3 种 reading/2 种 gender;柊木さん 6 章 4 target/5 reading;大海渡女史 2 章 reading 完全不同;龍田川 2 章 gender {男,女};ＯＬさん 5 章 3 target/5 reading。
- illustrate_reference 768 值中 ≤20 字符占 606(79%)——短值,exact 匹配投票可行(用户例子:B CUP/C CUP/Big size → Big size)。
- 术语 83 source,31 个多章出现(服食ウイルス 10 章、全裸生活 9 章、チ×ポ 8 章)——只投多章冲突术语,成本可控。
- glossary.db 32 条非空 aliases 无 canonical 归并;「柊木さん→柊木小姐」「羽根田先生→羽根田教授」独立译法实存。
- 消费端 `terms_in`(store.py:534)按 `term.source`+aliases 匹配(:149-150)——合并时**保留被并入行**(删行丢正文命中),canonical 主条目 + aliases 同步。

## Requirements

### R1 — 多源 canonical de-alias(LLM auto + 手动覆盖)
- 输入三源:① 抽样 bible(strong,`sampling_characters`)② 逐章 staging(cheap,`character.json`,raw source)③ glossary.db 既有 aliases。排除 csv NER reviewed(人工 review 物,晚于 auto 流程)。
- LLM canonicalization:合并同人变体 → canonical 簇 `{canonical: {aliases, manual}}`。
- **手动覆盖永远赢**:`canonical.json` `manual:true` 条目 LLM 不覆盖;喜欢的书事后手动 review。
- `canonical.json` = SSOT(proposal + overrides + conflicts,可版本控制);失败标 `retryable` 不写 accepted,重跑收敛。
- canonical 影响 `analysis.json`(收敛条目 + aliases)与 `glossary.db`(合并 + aliases + conflict)。

### R2 — MAJOR VOTING(全字段,逐角色 1 次 strong 调用)
- 输入 = 抽样 entry + 该角色全部章 raw 证据(含已知_context 反馈前原始值)。
- **逐 key 逐值计票**(per-key-per-value),含嵌套字段逐叶键(illustrate_reference 12 键 / sexual_desire 5 键):多数优先 → 抽样 tie-break → 信息量最大 → LLM 自由裁决 + 记 conflict。
- 抽样定位:仅作 tie-break 权威,不作普通一票。
- 冲突落点:角色 → `canonical.json["conflicts"]`(或 analysis.json["conflicts"]);术语 → `term_conflicts`。不写 glossary status,不影响翻译注入。
- 失败回退抽样 entry,零中断。

### R3 — 时机与稳定
- 暂存保留 raw;归并时先 de-alias 再 digest(canonical source 为 key)。
- 重 merge 触发 = 证据 digest 变 OR manual overrides 变;不变 → 逐位元不变、零 LLM。
- 手动改 canonical.json → 受影响 canonical 角色重 merge。
- 存量迁移:证据已有,只重跑归并,不重跑 chapter 分析。

### R4 — 术语同机制
- 术语走同机制(混合 de-alias + 投票),只投**多章出现**的术语(31/83),单章术语直接收编。
- 跨域条目(「俺」)保持术语身份,角色侧只做别名引用。
- terms 加 aliases 字段。

### R5 — glossary.db 同步
- canonical 合并:**保留被并入行**(terms_in 按 source 匹配,删行丢正文命中),canonical 主条目 upsert aliases(∪ canonical aliases),target 冲突记 term_conflicts。
- 不覆写既有 target(sacrosanct);独立译法行(柊木さん→柊木小姐)保留。

### R6 — 口癖/敬語開關（drop_speech_marks，長篇場景，2026-08-22 主上裁示）
- config `canonical.drop_speech_marks`（預設 False）。開啟（長篇家族小說）時：
  1. **canonicalize prompt 注入規則**：口癖/敬語——代名詞（俺/僕/私/君/お前 等）+ 敬語後綴（さん/くん/ちゃん/君/様/殿/先生，含 人名+敬語 如 波多江くん）——**不得獨立成 canonical 主條目**；僅可在與明確人名同章共現且有語境證據時作為該人名 alias，無法確定歸屬則保持獨立。
  2. **glossary 同步過濾**：canonical 主條目命中口癖/敬語清單 → 不同步為獨立行（既有行保留）。
- 關閉（小品 R-18，預設）：現況，俺 等 1-vs-1 解消照舊。
- **不刪既有 alias**（非刪 alias）；alias 歸一僅限「主條目用該自稱」的語境事實——不可反推「用俺自稱的波多江君 = 波多江秀一」（長篇多人共用俺）。

## Out of Scope

- 逐章增量 canonicalize 的 cluster 级 digest(简化:手动改 → 受影响角色重 merge)。
- 跨文件事务 / mutation journal(个人工具,digest 门控 + 幂等重跑够)。
- 人工 provenance 审计。
- 逐章准入闸 / LLM 输出长度保护 / prescan 抽样策略。
- csv NER reviewed 实体。

## Acceptance Criteria

- [ ] 真实书重跑:25 条角色收敛到 canonical 簇(gold fixture exact:波多江秀一{波多江,俺,秀一}、与野莉々子{与野,莉々子,莉々子ちゃん}、大海渡幸代{大海渡女史,大海渡幸代,大海渡幸代教授}、柊木静音{柊木,柊木さん,静音,静音さん}、羽根田教授{羽根田,羽根田先生});每条目含 `aliases`;`canonical.json` 生成。
- [ ] 全字段投票:多数胜;抽样 tie-break;信息量最大;拿不准记 conflicts(fake_llm 契约测试四分支 + 嵌套叶键计票)。
- [ ] 跨章冲突字段(与野 target/reading/gender、龍田川 gender)投票收斂到单值。
- [ ] glossary.db:被并入行保留;canonical 主条目 aliases 同步;「柊木さん→柊木小姐」独立译法保留;target 冲突记 term_conflicts。
- [ ] 手动 `canonical edit`:canonical.json 变 → 受影响角色重 merge;LLM 不覆盖 manual 条目。
- [ ] digest 稳定重跑:证据不变 → 逐位元不变、零 LLM。
- [ ] 术语:多章术语投票,单章收编;「俺」保持术语身份。
- [ ] `uv run pytest` + `uv run ruff check .` 全绿;新增 canonical/voting/CLI 测试。

## Notes

- 复用 `_reconcile_bible` digest 门控骨架、`merge_character_bible` 调用点、glossary aliases 列。
- 成本:1 次角色 canonicalize + ~8 次角色投票 + ~31 次术语投票(仅多章)。
- 风险:LLM canonicalize 错合并 → 缓解:manual 覆盖永远赢 + canonical.json 可版本回滚;错合并只影响 bible 展示,翻译命中靠保留行兜底。