# 10 — CLI canonical list/edit

**What to build:** `trans-novel canonical list <book>`（映射/conflict 表格）与 `trans-novel canonical edit <book> <source> --canonical <C> [--alias <a>]...`（改映射，manual:true，双写 canonical.json + 触发重 merge）。book 参数契约 = 源档路径（`_runstore_for`）。加入 `_API_CHECK_EXEMPT_COMMANDS`。

**Blocked by:** 01、06

**测试文件:** `tests/test_canonical_vote.py`（TestCanonicalCli）

- [ ] list：表格含 canonical → aliases（manual 标记）+ conflicts
- [ ] edit：source 改挂 canonical C（manual:true）；alias 追加；重 merge 触发（hash 变）
- [ ] book 参数走 `_runstore_for`（源档路径契约）