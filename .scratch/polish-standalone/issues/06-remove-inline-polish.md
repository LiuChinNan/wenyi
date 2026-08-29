# 06 — 移除 inline polish（硬刪）

**What to build:** 刪 `config.py` `pipeline.polish` 欄位+預設；`cli.py` `--polish/--no-polish` flag + `config.pipeline.polish = polish`（:294、:477）；`orchestrator.py` inline 分支（:2834-2837）、`"polish": ...`（:567）、`polished=...`（:1444）。`Polisher` 成員保留（run_polish 用）。無 deprecated shim。

**Blocked by:** 04

**Status:** ready-for-agent

- [ ] `translate` 不再潤色（對照無變化）
- [ ] `translate --help` 無 --polish；config schema 測試更新