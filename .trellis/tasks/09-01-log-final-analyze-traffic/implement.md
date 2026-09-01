# Implement — log final analyze traffic

> **DEPRECATED** — 本執行計畫為 v1 方案，已由 `prd.md` v2 取代（base 層 LLM I/O 雙日誌 + `log_llm_io`）。
> 以下 checklist（`append_traffic` / 白名單 / 復現器）屬 v1，未實作。
> Deprecated by `prd.md` v2 (2026-09-01)。

## Checklist

- [ ] 1. `RunStore` 加 `traffic_path` + `append_traffic(record)`（追加式 JSONL，`a` 模式写，`try/except` 不抛）
- [ ] 2. `Analyzer` 加 `_sanitize_keys` 白名单 + `_traffic_sink` 回调；`vote_merge_style/character/term`、`canonicalize_sources` 在 `_ask_json` 前后记 `messages`/`response_text`/`parsed` 到 sink（不改返回值语义，仅加日志）
- [ ] 3. `UnderstandingService` 注入 sink：`__init__` 或 `build` 内 `self._runtime.analyzer.set_traffic_sink(store.append_traffic)`，`_finalize_style` / `_reconcile_bible` 调用前后带 `kind` 上下文
- [ ] 4. 复现器 `trans_novel/tools/replay_final_style.py`：复刻 `_gather_style_evidence` / `_style_evidence_digest` 逻辑，渲染 `VOTE_MERGE_STYLE_SYSTEM/USER` 等 `messages`，检查 `"$tgt_label"` 残留、`content_len`、 `parse_json_loose` 后键，支持 `--live` 才调 LLM
- [ ] 5. 测试 `tests/test_traffic_log.py`：`append_traffic` 追加式、白名单丢 `","` 键、复现器离线检查
- [ ] 6. `uv run ruff check` + `uv run pytest -q` 全量绿
- [ ] 7. 手工复现：`uv run python -m trans_novel.tools.replay_final_style --state state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All --no-live` 打印 `has_dollar` / `parsed_keys`，确认畸形点

## Validation Commands

```bash
uv run ruff check trans_novel/pipeline/runstore.py trans_novel/agents/analyzer.py trans_novel/pipeline/understanding.py
uv run pytest -q
uv run python -m trans_novel.tools.replay_final_style --state state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All --no-live
ls -lh state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/llm_traffic.jsonl
```

## Rollback Points

- 任一步失败回退该文件修改，保持 `analysis.json` 不动。
- 日志写失败不影响归并（吞异常）。

## Review Gates

- PRD 终局 4 类流量全量可追溯
- 逐位元不变契约不破（`save_analysis` 时机不变）
