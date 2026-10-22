# PRD：消滅 LLM 請求位元組級重放（根因修 + 冪等保險）

> 證據見 `research/llm-redundancy-analysis.md`（全部 file:line / ts 實證，無空想）。

## 問題

跑 `./pipe_p1.sh onethree-那些年，属于我的校园女神（改写）.epub`（2026-10-22 快照）：

- 3,268 條 LLM 請求中 **909 條（27.8%）是位元組級完全相同的重放**，浪費 16.8MB chars。
- 其中 868 條發生在乎同一 run 內（resume 續跑機制無關）。
- 根因：`vote_merge_character` 的 source-mismatch 門檻不認 alias 簇 →
  同簇（如 `老陈` master / `肥宅陈` sampling base）回應被整包判死 →
  digest 永不推進（R3 follow-up 設計）→ 逐章 reconcile 重燒同一請求。

## 需求

- **A（根因）**：`trans_novel/agents/analyzer.py` `vote_merge_character` 的
  `source_mismatch` 判定加寬：`llm_source` 與 requested canon **或簇內任何已知名**
  （cluster aliases、sampling base.source、章證據字面）經 `_source_matches` 正規化後相等
  → 不判死；命中非 canonical 名時強制 `data["source"] = source` 後走正常合併路徑
  （source 欄仍受 `_source_form_on_accept` 字面契約管轄）。
- **B（保險層）**：LLM 請求位元組級 memoize——key =
  (stage, tier, json_mode, max_tokens, messages 完整序列)；命中 → 直接回放快取回應。
  持久化為 **JSON state**（`state/<book>/llm_replay_cache.json`，
  `write_json_atomic`），不動 glossary sqlite；**glossary SSOT 鍵除外**的
  LLM 輸出保護原則照適用（memoize 是重放非丟棄，不違 64 上限例外）。

## 驗收標準（可觀測）

1. 單元：構造 `source="老陈", base.source="肥宅陈"`、LLM 回 `source="肥宅陈"` 的
   vote case → 現在走「強制正名+合併成功」分支，不再 fallback；
   現有 vote/canonical 回歸測試全綠（byte-identical / 關鍵子串斷言）。
2. 單元：LLM client 對同 payload 二次呼叫 → 第二次 0 網路（fake provider 計數器），
   回應位元組一致。
3. 端到端：重跑該書 pipeline（可償 resume 快跑）
   → `llm_request_logs.jsonl` 中位元組級重複請求從 909/3268 型態
   收斂至 ≤ resume 級（<5%），`characters_digest` 內 `老陈` 類鍵落盤。
4. ruff + pytest 全綠。

## 不做

- C 案批合成多 canon 單請求（違 R2/R4 逐角色契約，YAGNI）。
- 不動 `_reconcile_bible` digest 推進語意本身（fallback 不寫指紋是正確設計；
  修的是「誤判 fallback」源頭）。
- 不新增 prompt 專門單測檔（既有回歸守衛即可）。
