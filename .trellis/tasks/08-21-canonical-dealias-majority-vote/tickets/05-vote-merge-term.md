# 05 — vote_merge_term（多章术语投票）

**What to build:** `Analyzer.vote_merge_term(source, sampling_entry, term_evidence, aliases, book_brief)`（strong）：术语版投票（source/target/reading/type/note），输出 `(merged, conflicts)`。terms 加 aliases 字段。失败回退抽样 entry。新增 prompts：`VOTE_MERGE_TERM_SYSTEM/USER`。

**Blocked by:** 02（计票）

**测试文件:** `tests/test_canonical_vote.py`（TestVoteMergeTerm）

- [ ] 多章术语 target 投票收敛（服食ウイルス实证）
- [ ] 失败回退抽样 entry
- [ ] merged 含 aliases