# 02 — 纯 Python 逐 key 逐值计票 + 裁决链

**What to build:** `analyzer.py` 模块级纯函数 `_count_votes`（per-key-per-value，嵌套字段逐叶键）与 `_resolve_votes`（裁决链：多数 → 抽样 tie-break → 信息量最大 → unresolved）。零 LLM、确定性、可单测。

**Blocked by:** None — can start immediately.

**测试文件:** `tests/test_canonical_vote.py`（TestVoteCounting / TestVoteResolution）

- [ ] `_count_votes`：标量字段计票；嵌套 dict（illustrate_reference 12 键 / sexual_desire 5 键）逐叶键计票；「不明」/空值不计票
- [ ] `_resolve_votes` 四分支：多数胜 / 抽样 tie-break（抽样不作普通一票）/ 信息量最大 / 平票 unresolved
- [ ] 与野实证：5 种 target 跨 8 章 → 收敛单值（多数）