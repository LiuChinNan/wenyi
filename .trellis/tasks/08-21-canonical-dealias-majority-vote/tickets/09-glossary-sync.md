# 09 — glossary.db 同步（保留被并入行 + aliases ∪ + term_conflicts）

**What to build:** `_finalize_bible` 归并后同步 glossary：canonical 主条目 `upsert_term`（aliases ∪ canonical aliases，target 冲突走既有 term_conflicts 路径，不覆写既有 target）；**保留被并入行**（不删，terms_in 按 source 匹配丢命中）；独立译法行（柊木さん→柊木小姐）保留。

**Blocked by:** 06、07

**测试文件:** `tests/test_canonical_vote.py`（TestGlossarySync）

- [ ] 被并入行保留（波多江/俺/秀一 行仍在 db）
- [ ] canonical 主条目 aliases 同步（∪ canonical aliases）
- [ ] 独立译法行保留（柊木さん→柊木小姐）
- [ ] target 冲突 → term_conflicts 记录（不覆写既有 target）