# Design — LiteLLM 雙後端並發=2

## 邊界與分層

- **LiteLLM proxy（Ubuntu，192.168.50.127:4000）**：路由 + 健康檢查 + 雙 deployment 管理。`master_key: sk-local-litellm`。
- **Wenyi 端**：只連 proxy（`openai-compatible` client），不直接連各後端。

## 數據流

```
Wenyi LLMClient.complete()
  → OpenAI SDK → proxy /v1/chat/completions
  → LiteLLM router 依 routing_strategy 分發到：
      - local-qwen-vllm  (vllm-ubuntu, healthy)
      - local-qwen-lmstudio (LM Studio Mac M4, unhealthy 422)
```

## 關鍵契約（實證自 /health）

- 兩 deployment 皆 `max_parallel_requests: 1` → 每端同時只處理 1 個請求。
- 並發=2 時，2 個請求拆 1+1（vllm 一個、lmstudio 一個），不會同端堆 2 個。
- `routing_strategy` 決定分發方式（least-busy / usage-based / simple-shuffle）。

## 失敗處理（grounded，非空想）

- Wenyi 重試白名單：`408/409/429/5xx`（`retrying.py:_RETRYABLE_STATUS_CODES`）。
- **422 是 4xx（非 429）→ `retry_reason` 回 None → 不重試**，直接失敗。
- Agent 契約：`_ask_json`/`_ask_text` 失敗回退預設值，不中斷管線。
- 因此 LM Studio 端 422 時，該並發請求失敗 → agent 回退預設值，`events.jsonl` 出現 `llm_ask_fallback`（非 retry 事件，因 422 不可重試）。

## 風險

- LM Studio（Mac M4）目前 unhealthy（422 response object 錯誤）。修法是 Mac M4 上 LM Studio 的 OpenAI 服務端問題（模型 `huihui-qwen3.8-27b-abliterated-mlx`），非 Wenyi 端可改。
- 若 LM Studio 端修好，並發=2 時兩端各承 1 請求，管線正常。

## 驗收（可觀測）

- `curl /health` 顯示 2 deployment 狀態
- smoke test：2 並發請求，各端延遲可觀測
- LM Studio 端失敗時 `events.jsonl` 的 fallback 事件
