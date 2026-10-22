# Implement：執行序

1. **A**：`analyzer.py` `vote_merge_character` —— 建 `_known_names` 集
   （source/aliases/base.source/證據字面，skip 未知占位）；
   `source_mismatch` 改為「llm_source 不與任何 known name `_source_matches`」；
   命中簇成員 → `data["source"] = source`。
   驗證：`uv run pytest tests/test_canonical_vote.py tests/test_canonical_dealias*.py`（相關既有檔）。
2. **A 單測**：新增 case 到既有 canonical/vote 測試檔——
   `vote_merge_character("老陈", base={"source":"肥宅陈",...}, llm 回 {"source":"肥宅陈",...})`
   → 回傳 merged.source=="老陈"、不走 fallback_out。
3. **B**：LLM client 入口插 memoize（key=sha256 完整 payload）+ RunStore
   `llm_replay_cache.json` 原子讀寫 + log_event 一條 memoize 標記 + 開關。
   驗證：fake provider 計數器單測（二次呼叫 0 網路）。
4. **端到端**：`./pipe_p1.sh 該書` 償跑（利用既有 state）→
   重算 `llm_request_logs.jsonl` 位元組重複率 ≤5%、`characters_digest` 落盤。
5. ruff + 全 pytest。
6. 各步驟 rollback = 單檔 git revert 級（無資料遷移）。

## Review gates

- 步驟 1 後：diff 只碰 mismatch 分支，不合併未命中簇。
- 步驟 3 後：memoize 開關預設關閉於測試，開啟於 CLI run。
