# 03 — LLM canonicalization（analyzer + prompts）

**What to build:** `Analyzer.canonicalize_sources(sampling, staging_sources, glossary_aliases, book_brief)`（strong tier）：输入三源（抽样 bible + staging raw + glossary aliases），输出 `{characters: {C: {aliases}}, terms: {T: {aliases}}}` 提案。失败 → 回退 identity 提案（source 自为 canonical）+ 标 retryable，不写 accepted。新增 prompts：`CANONICALIZE_SYSTEM/USER`。

**Blocked by:** 01（canonical.json 读写）

**测试文件:** `tests/test_canonical_vote.py`（TestCanonicalize）

- [ ] fake_llm 契约：提案输出 shape 正确（aliases 不含 canonical 自身）
- [ ] LLM 失败 → identity 提案 + retryable=True（不中断）
- [ ] manual 合并：既有 manual 条目不被 LLM 提案覆盖（orchestrator 层合并）