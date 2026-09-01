# Design — log final analyze traffic

> **DEPRECATED** — 本設計為 v1 方案（終局 4 類 `llm_traffic.jsonl` + 復現器 + Analyzer 白名單），
> 已由 `prd.md` v2 pivot（全域 base 層 LLM I/O 雙日誌 + `log_llm_io` 開關）取代。
> Deprecated by `prd.md` v2 (2026-09-01)。v1 方案未實作，僅留作歷史軌跡。

## 1. Why / What

**Why**：章级成功但终局 `genre/tone` 空，现有 `events.jsonl` 不记 request，无法判定 prompts 渲染残留 `$tgt_label` 或 LLM 畸形 JSON `{" ,": null}` 的来源。需把终局 4 类 LLM 往返（style/character/term/canonical）全量落盘，并给一键复现器离线重放渲染后 prompt 是否含残留占位。

**What**：新增 `state/<slug>/llm_traffic.jsonl` 追加式流量日志 + `scripts/replay_final_style.py` 复现器 + `Analyzer` 白名单净化（可选但纳入本 task）。

**Not doing**：不改 `json_repair`、不改 tier、不落 `analysis.json` 新字段。

## 2. Boundaries & Contracts

- 调用链：`UnderstandingService._finalize_style` → `Analyzer.vote_merge_style` → `Agent._ask_json` → `LLMClient.complete_json` → `parse_json_loose` → `json_repair`
- 复用点：`RunStore.log_event` 已线程聚合（`events.jsonl`），新增 `RunStore.append_traffic` 专用于 `llm_traffic.jsonl`（与 `events.jsonl` 并存，避免污染事件语义）。
- 日志位置：`RunStore.traffic_path` = `os.path.join(run_dir, "llm_traffic.jsonl")`（复刻 `events.jsonl` 追加写，不经原子替换，允并发追加但主线程串行写）。
- 规格：每行 `{"ts": iso, "stage":"Analyzer", "tier":"cheap", "kind":"style|character|term|canonical", "key": canonical/source 或 "", "model": tier_cfg.model, "messages": [{"role":"system","content":...},{"role":"user","content":...}], "response_text": str, "parsed": any, "finish_reason": str}`
- 净化：`Analyzer._sanitize_vote_result` 白名单仅保留已知 outcome 键（`tone/narration/.../style_guide/style_conflicts` 等），丢弃 `","`。

## 3. Data Flow

```
_prepare_locked (analysis=analyze(sample)) 
  → UnderstandingService.build
    → _map_chapter_evidence (wave 池，逐章 analyze_chapter → chapter_analysis + staging)
    → _reconcile_bible (digest 门控 → canonicalize_sources → vote_merge_character/term，按 canonical 串行)
    → _finalize_style (style_digest 门控 → vote_merge_style)
    → _finalize_bible (落盘)
    → synopsizer.book_synopsis
```

日志插入点（主线程）：
- `_finalize_style` 内 `voted = analyzer.vote_merge_style(...)` 前后：记 request messages（由 analyzer 内构造）与 response。
- `_reconcile_bible` 内 `proposal = analyzer.canonicalize_sources(...)` 与循环 `vote_merge_character/term` 的 `as_completed` 归并后（保持现有串行，暂不并行）。
- 为不改 Analyzer 签名，改为 Analyzer 方法内写 `self._traffic_sink` 回调（由 `UnderstandingService` 注入 `store.append_traffic`），或由 `UnderstandingService` 在调用前后用 `client` 拦截（选前者，改动最小）。

复现器：`trans_novel/tools/replay_final_style.py` 读 `store.load_analysis()` / `store.load_character_evidence()` / `store.load_term_evidence()` / `store.load_canonical()`，按 `_reconcile_bible` 同逻辑重算 `chapter_values/snapshot/style_digest`，调 `prompts.render` 产 `messages`，不发 LLM，仅打印 `len`/`has_dollar`/`parsed_keys`，可选 `--live` 才发 LLM。

## 4. Failure Modes

- 日志写失败不得中断归并：`append_traffic` 内 `try/except` 吞异常 + `logging.warning`。
- `messages` 过大（>64k）：仍全量写，JSONL 单行可能大，但复现器可 `--no-messages` 截断；不二次落分文件以保简单。
- 并发 wave 场景：`_incremental_reconcile` 在 wave 末主线程调 `_reconcile_bible`，日志天然串行，无需锁。

## 5. Alternatives

- A) 在 `LLMClient.complete` 层统一日志：优点全量，缺点含 translate/polish 海量流量，噪音大。否决，限定终局 4 类。
- B) 复用 `events.jsonl` 的 `llm_request` 事件：优点单文件，缺点事件与流量语义混，且事件文件已大。否决，并存 `llm_traffic.jsonl`。

## 6. Compatibility & Rollback

- 新增文件 `llm_traffic.jsonl` 旧代码忽略，无兼容问题。
- 回滚：删 `RunStore.traffic_path` / `append_traffic` / 复现器脚本即可，`analysis.json` 无改。

## 7. Verification

- `uv run pytest -q` 全量；新增 `tests/test_traffic_log.py` 单测 `append_traffic` 追加式与白名单净化。
- 手工：`uv run python -m trans_novel.tools.replay_final_style --state state/<slug>` 打印 `has_dollar_placeholder` 与 `parsed_keys`，在坏 `analysis.json` 上复现 `","`。
