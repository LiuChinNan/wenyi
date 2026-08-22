# 07 — _reduce_terms 术语归并（多章投票 / 单章收编）

**What to build:** `orchestrator._reduce_terms`：术语按 canonical 分组；多章出现（≥2 章）术语走 vote_merge_term（LLM），单章术语纯 Python 收编；输出 terms 含 aliases；`terms_digest` 改 per-canonical dict（旧 string 兼容：首轮全量重投一次）。「俺」保持术语身份（角色侧仅别名引用）。

**Blocked by:** 05、06

**测试文件:** `tests/test_canonical_vote.py`（TestReduceTerms）

- [ ] 多章术语投票、单章收编（31/83 实证）
- [ ] terms_digest dict：证据不变 → 不重投、逐位元不变
- [ ] merged terms 含 aliases