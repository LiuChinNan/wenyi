# 降 input tokens parent：上下文蒸餾（高熵只留）

## Goal

全書管線 LLM input 降本 + 防注意力稀釋：glossary/known_context/rich_bible 三處只留高熵；逐章檢出數不掉，滿熵免回寫。來源 `HANDOFF_0906_1002.md`（ch6/11/14/15 角色真掉，疑 known_context 過大致稀釋）。

## Task map

- `09-06-glossary-dump-trim`：glossary 注入精簡 + rowid 序（Staged 前半，可先行）。
- `09-06-known-context-distill`：known_context 身份映射化（Staged 前半，可先行）。
- `09-06-translator-rich-dedup`：translator 三重疊去重（Staged 後半，依賴 speaker 口徑）。
- `09-06-full-entropy-skip-merge`：滿熵免回寫閘（Staged 後半，依賴 Q-B 定義落定）。
- 測量 harness：`09-06-llm-log-audit`（跨任務，input tokens + 章對章數）。

## Cross-child acceptance

- [ ] 四子驗收全綠；`llm_request_logs.jsonl` 量得 input tokens 下降。
- [ ] 試點書章對章角色/術語數不掉（尤其 ch6/11/14/15）；digest 15/15 合規。
- [ ] ruff + pytest 綠；無 prompt 專門單測（調度硬約束）。

## Out of scope

- target 語言（`09-06-term-target-lang`）、speaker null（`09-06-speaker-null-fix`）正交。
- 1-req 全包/dialog 併統掃（D5 已拒）。

## Open Questions

- Q-B DECIDED（2026-09-06）：A。子 `09-06-full-entropy-skip-merge` prd 已鎖定義，可排期（Staged 後半）。
- Q-C DECIDED（2026-09-06）：A。子 `09-06-translator-rich-dedup` prd 已鎖口徑。
