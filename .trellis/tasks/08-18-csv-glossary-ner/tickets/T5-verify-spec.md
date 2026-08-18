# Ticket T5: 全量验证 + spec 更新

> 依赖 T1-T4。

## 阻塞边
- T1-T4 全部绿。

## 改动点
- `.trellis/spec/backend/flow-diagrams.md`：追加 `ner_candidates.csv = reviewed SSOT` 契约段（`ner_scope` all/chapter、机制 B 直取、stale 校验、lexicon 机制 A 保显示、split/aggregate 签名改）。
- 不 git commit（Phase 3.4 统一提交）。

## 验收
- `uv run ruff check trans_novel/ tests/` 绿
- `uv run pytest -q` 绿（test_nlp_real.py 并发资源竞争除外，单跑通过即可）
