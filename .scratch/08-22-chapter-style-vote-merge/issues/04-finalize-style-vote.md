# 04 — `_finalize_bible` 风格投票 + digest 门控

**What to build:** 终局归并扩展：从 narrative 章 `chapter_analysis` 收集逐章 6 键值（排除 meta 章）→ 与抽样 6 键 + meta 排除集合算 `style_evidence_digest`。digest 命中 → 不重投、不 save、analysis.json 逐位元不变；digest 变 → 1 次 `vote_merge_style` → 覆写 6 键 + `style_guide` + `style_conflicts` + `style_digest` 并 save。

**Blocked by:** 03

**Status:** ready-for-agent

- [ ] `_gather_style_evidence` 排除 meta 章、收集 6 键值
- [ ] `_style_evidence_digest` 稳定且证据变即变
- [ ] `_finalize_bible` digest 命中 → 零 LLM、逐位元不变
- [ ] `_finalize_bible` digest 变 → 写 6 键 + style_guide + style_conflicts + style_digest
- [ ] 旧 analysis.json 无 style 键 → 读容缺失；回退抽样不 wipe
