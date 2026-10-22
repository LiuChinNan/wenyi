# Design：vote mismatch 簇感知 + LLM payload memoize

## 邊界

- 動檔：`trans_novel/agents/analyzer.py`（A）、`trans_novel/llm/`（B，client 或
  orchestrator 側按月既有多 provider 分層插最少改動點）、state store /
  RunStore（B 持久化）。
- 不動：`_reconcile_bible` 簽名與 digest 語意、prompts 模板、tier/重試契約。

## A：mismatch 門檻加寬

```
一群已知名 = {source} ∪ aliases ∪ {base.source} ∪ {e["source"] for e in chapter_evidence if known}
source_mismatch = llm_source 非空 且 不在 {以 _source_matches(l, known) 任一為 True}
```

- 命中非 canonical 成員 → `data["source"] = source`（不合併他名；canon 身份鍵不動）
  → 走既有「single-root + fields 校驗」路徑。
- 全部不命中 → 維持現 fallback 行為（真錯形保護不變）。
- 風險：把 LLM 回的「另一真實角色名」誤併 → 以 alias 簇語意封頂；
  aliases 參數已在函式簽名中，零新資料。

## B：payload memoize

- 插點：`LLMClient.complete` 入口（涵蓋所有 provider / 所有 agent）。
- Key：sha256(stage|tier|json_mode|max_tokens|messages canonical json)。
- 快取值：完整回應（同 `llm_request_logs.jsonl` 的 content 欄形狀）。
- 持久化：RunStore 新欄 `llm_replay_cache.json`（原子寫、載入一次、請求達 flush
  週期落盤；崩潰損失 = 重放一次的成本，可接受）。
- 命中時照寫 `llm_request_logs.jsonl` 一條 memoize 標記（log 只增不斷，
  統計仍可算重複率）。
- 失效策略：不做 TTL/大小上限淘汰 lazily——單書快取隨 state 目錄 lifecycle，
  重跑同一書即命中的目標情境。

## 取捨

- memoize 是**位元組級**（非語意級）：手動改 prompt 同字（極罕）會重放上輪答案
——以「同一 payload 必同答案」語意為契約，文件記載。
- memoize 對 fake provider 測試需可關閉（env/config 開關，測試預設 off，
  A 的單測直接打 analyzer 不受影響）。
