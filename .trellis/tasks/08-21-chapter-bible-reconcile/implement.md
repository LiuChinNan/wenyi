# Implement: 逐章证据增量归并回 book-scope bible

## Ordered Steps
1. 研读 `orchestrator.py` `_merge_bible` (`:1490-1569`) 与 `_render_accumulated` (`:1333-1402`)，
   确认 digest / `merge_character_bible` 调用契约（已读，见 design §2）。
2. 抽取/复用 `_merge_bible` 的 digest 判定为 `_incremental_reconcile(store, book_brief)`：
   - 同 `_merge_bible` 的 `needs_merge` 逻辑，但**不重建整份 `analysis["characters"]`**，
     仅 upsert 新/变化 source 的 merged 条目；既有条目 rich 字段保持（append-only 吸收新别名/笔记）。
   - 调用点：逐章循环 `save_character_evidence`/`save_term_evidence` (`:1322-1323`) 之后。
3. 改 `_render_accumulated`：优先从 `load_analysis()["characters"]`（bible）渲染；
   `load_analysis` 为空时退化 raw evidence（保持向后兼容）。
4. 把 `analyze_chapter` 的 `known_context` 传参改为上述 bible 派生文本（`:1310-1312`）。
5. 保留结尾 `_merge_bible` 调用不变（幂等、digest 门控）。
6. 新增/调整单测（见 design §7）。

## Validation Commands
- `uv run pytest tests/ -k "reconcile or bible or accumulated" -q`
- `uv run ruff check trans_novel/pipeline/orchestrator.py`
- 真实书重跑：`trans-novel prepare <book>` 后
  `grep bible_character_merged events.jsonl | wc -l` 对比新 source 数；
  `grep bible_merge_skipped` 应出现于证据不变章。

## Review Gates
- trellis-check 跑 lint + 单测 + 跨层一致性。
- 真实书重跑对比：逐章角色覆盖 ≥ 当前 evidence 级，且 known_context 含归并名字（无回归）。

## Rollback
- 若 bible 反馈导致下游章退化：回退步骤 3-4（known_context 改回 raw evidence），保留增量归并本身。
