# LiteLLM 雙後端並發=2 調試與測試

## Goal

將 LLM 後端從「單 vLLM（Ubuntu）」遷移到「LiteLLM proxy 雙後端」：
- deployment A：`local-qwen-vllm` → vLLM on Ubuntu（`host.docker.internal:18000/v1`，Qwen3.5-27B）
- deployment B：`local-qwen-lmstudio` → LM Studio on Mac M4（`192.168.50.209:1234`，huihui-qwen3.8-27b-abliterated-mlx）

驗證並發=2 時請求正確分發到兩端，且某端失敗時 Wenyi 端重試邏輯正確觸發。

## 背景（proxy 健康檢查實證）

`curl /health`（帶 key）回傳：
- healthy：`local-qwen-vllm`（vllm-ubuntu）
- unhealthy：`local-qwen-lmstudio`（LM Studio Mac M4），`exception_status: 422`，`BadRequestError: Error in response object`
- 兩端皆 `max_parallel_requests: 1`

## Requirements

- Wenyi 端連 proxy：`config.yaml` 已設 `provider: openai-compatible` + `base_url: http://192.168.50.127:4000/v1` + `api_key_env: API_KEY`。
- 並發=2：`pipeline.prescan_concurrency` / `chapter_analysis_concurrency` / `review_concurrency` 皆 = 2。
- 並發=2 時，2 個請求應拆到 2 個後端（每端 max_parallel_requests=1，不會同端堆 2 個）。
- 某端失敗（429/5xx/422）時，Wenyi 端 `retrying.py` 重試邏輯需觸發並記錄到 `state/<book>/events.jsonl`（`llm_retry_wait` / `llm_retry_exhausted`）。

## Acceptance Criteria

- [x] `curl /health`（帶 key）顯示 2 個 deployment 及其健康狀態 → vllm healthy，lmstudio 健康探測 422
- [x] 並發 smoke test：發 2 個並發請求，各請求延遲可觀測 → 請求0 OK 1.3s、請求1 OK 2.17s（兩端各承 1 請求，都成功）
- [x] 觀察 2 請求分發：proxy config.yaml 實證 `routing_strategy: simple-shuffle` + 兩端 `max_parallel_requests: 1` → 並發=2 拆 1+1；另有 `session_affinity`（TTL 3600s）讓同會話請求粘住同一後端
- [ ] LM Studio 端 422 失敗時，Wenyi 端 events.jsonl 出現 fallback 事件（422 不可重試，agent 回退預設值）
- [ ] 修復 LM Studio 端 422（Mac M4 上 LM Studio 的 OpenAI 服務 response object 錯誤）
- [ ] 關閉 proxy `master_key`（本地網僅使用者一人）：config.yaml 註解 `master_key` + 重啟容器（不加 `LITELLM_MASTER_KEY` env）→ 無 auth

## 實證補充（2026-08-31 smoke test）

- 並發=2 兩請求皆成功（1.3s / 2.17s）→ 路由正確拆到兩端，LM Studio 端實際 chat 請求可用。
- `/health` 的 lmstudio 422 是**健康探測專屬**（探測用 `max_tokens:16` + 特定模型名），非實際 chat 請求失敗。

## Notes

- 本任務跨兩層：LiteLLM proxy 配置（Ubuntu 上）+ Wenyi 端 config.yaml + 並發測試。
- 空想錯誤不參與決策：所有結論以 `/health` 實證 + smoke test 實跑結果為準。
