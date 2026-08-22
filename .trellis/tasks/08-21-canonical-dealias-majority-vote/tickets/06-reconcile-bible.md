# 06 — _reconcile_bible 归并重排（先 de-alias 再 digest）

**What to build:** `orchestrator._reconcile_bible`：① canonicalize 门控（canonical.json 缺失 / 有未映射 source / retryable → LLM canonicalize，manual 不覆盖，失败标 retryable）② 证据按 canonical 分组 → digest 按 canonical source 计 ③ 逐 canonical 角色 vote-merge ④ conflicts 写 canonical.json["conflicts"] ⑤ 旧 raw-source characters 丢弃（Q7=A）。digest 稳定 → 逐位元不变、零 LLM。

**Blocked by:** 01、03、04

**测试文件:** `tests/test_canonical_vote.py`（TestReconcileBible）+ 更新 `tests/test_chapter_bible_reconcile.py`、`tests/test_evidence_merge.py` 中 patch `merge_character_bible` 的用例

- [ ] canonicalize 门控：未映射 source → 1 次 canonicalize；全映射 → 0 次
- [ ] digest 按 canonical：别名证据归到 canonical 角色，digest 稳定重跑逐位元不变
- [ ] 手动 edit canonical.json（hash 变）→ 受影响角色重 merge
- [ ] 25 条 raw → gold fixture 5 簇 exact（fake_llm 返回 gold 提案）
- [ ] conflicts 落 canonical.json["conflicts"]