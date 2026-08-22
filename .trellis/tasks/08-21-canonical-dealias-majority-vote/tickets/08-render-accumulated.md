# 08 — _render_accumulated 渲染 canonical + aliases

**What to build:** `orchestrator._render_accumulated`：渲染归并后的 bible 时显示 canonical 名 + aliases（角色与术语），使下一章 known_context 读到规范化名字与别名。bible 为空仍退化 raw evidence。

**Blocked by:** 06、07

**测试文件:** `tests/test_canonical_vote.py`（TestRenderAccumulated）

- [ ] 输出含 canonical 名与 aliases（如「波多江秀一（别名：波多江、俺、秀一）」）
- [ ] bible 为空 → 退化 raw evidence