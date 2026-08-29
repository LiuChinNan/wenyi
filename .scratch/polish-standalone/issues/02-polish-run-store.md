# 02 — PolishRunStore + StageRun 共用抽取（有條件）

**What to build:** `state/<book>/polishes/polish-<ts>/` 目錄：`before/`、`after/`、`result.json`（status/termination/summary/error/digests）、`events.jsonl`、`usage.json`。先試從 `runstore.py` 抽輕量 `StageRun` 基底（目錄命名/原子 JSON/events/usage/result status 骨架）供 `PolishRunStore` 使用；**stop rule**：抽取若改變 review 產物格式或測試 → 退回獨立 `PolishRunStore`（複用 `_write_json` 模式），review 一行不動。

**Blocked by:** None — can start immediately

**Status:** ready-for-agent

- [ ] `PolishRunStore` 建立 run dir + 原子寫 before/after/result/events/usage
- [ ] 單測：PolishRunStore 生命週期（start→snapshot→finish）
- [ ] `uv run pytest tests/ -k "review"` 全綠（抽取未破壞 review 產物格式）