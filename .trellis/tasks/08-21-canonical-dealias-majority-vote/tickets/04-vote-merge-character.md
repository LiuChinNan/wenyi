# 04 — vote_merge_character（逐角色 1 次 strong）

**What to build:** `Analyzer.vote_merge_character(source, sampling_entry, chapter_evidence, aliases, book_brief)`（strong，逐角色 1 次）：内部用 `_resolve_votes` 计票 + LLM 综合 rich 字段与自由裁决，输出 `(merged_entry, conflicts)`。merged entry 含 `aliases` 字段。失败回退抽样 entry（零中断）。新增 prompts：`VOTE_MERGE_CHARACTER_SYSTEM/USER`。

**Blocked by:** 02（计票）、03（canonical 概念）

**测试文件:** `tests/test_canonical_vote.py`（TestVoteMergeCharacter）

- [ ] 身份字段（target/reading/gender）投票结果权威（LLM「不明」不覆写）
- [ ] rich 字段（note/age/sexual_*/illustrate_reference）LLM 有值优先、否则投票结果兜底
- [ ] 自由裁决 key → 记 conflict（canonical/key/values/resolved/reason）
- [ ] LLM 失败 → 回退抽样 entry + 确定性投票结果
- [ ] 嵌套叶键：illustrate_reference.hair 投票收敛