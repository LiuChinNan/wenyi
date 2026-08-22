# 01 — RunStore canonical.json 读写 + hash

**What to build:** `state/<book>/canonical.json` 的原子读写（`RunStore.load_canonical/save_canonical` + `canonical_path`），并提供一个确定性 hash（characters/terms 映射），供 reconcile 门控判断「manual 覆盖变更 → 受影响角色重 merge」。

**Blocked by:** None — can start immediately.

**测试文件:** `tests/test_canonical_vote.py`（TestCanonicalStore）

- [ ] round-trip：save 后 load 逐位元一致（原子写，`write_json_atomic`）
- [ ] 文件不存在 → load 返回 None
- [ ] canonical hash：同内容同 hash；改 aliases / manual / canonical key → hash 变