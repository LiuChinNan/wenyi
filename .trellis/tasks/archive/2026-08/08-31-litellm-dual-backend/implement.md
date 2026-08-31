# Implement — LiteLLM 雙後端並發=2 測試

## 有序步驟

1. [x] 驗證 proxy 存活 + 模型清單（`/health` + `/v1/models` 已完成，master_key=sk-local-litellm）
2. [x] 建 `smoke_concurrent.py`：發 2 個並發請求（用專案 `build_client` + `complete`）
3. [x] 跑 `API_KEY=sk-local-litellm uv run python smoke_concurrent.py` → 兩請求皆 OK（1.3s / 2.17s）
4. [ ] 觀察 2 請求分發 → 延遲差（1.3s vs 2.17s）已顯示拆到兩端；確認 deployment 身分需在 **Ubuntu 上**跑：
   - 看 proxy 配置（`routing_strategy` + deployment 映射）：`cat ./litellm/config.yaml`
   - 看容器日誌（request_id → deployment）：`docker logs --tail=200 litellm 2>&1 | grep -iE "local-qwen|deploy|route|request"`
   - 完整 routing 日誌需 `LITELLM_LOG=INFO`（docker run 加 `-e LITELLM_LOG=INFO`，或 config.yaml `litellm_settings.verbose: true`）
   - LiteLLM UI：`http://192.168.50.127:4000/ui`
   - proxy 部署：`docker run -d --name litellm --add-host=host.docker.internal:host-gateway -p 4000:4000 -v ./litellm/config.yaml:/app/config.yaml:ro docker.litellm.ai/berriai/litellm:main-latest --config /app/config.yaml`（`--add-host` 讓容器連到 host 上的 vLLM `host.docker.internal:18000/v1`）
   - **routing 實證**：`routing_strategy: simple-shuffle` + `max_parallel_requests: 1`/端 → 並發=2 拆 1+1；`session_affinity` TTL 3600s 讓同會話粘住同一後端

4b. [x] **並發=2 複驗（改動後）**：smoke test 兩請求皆 OK（3.01s / 2.2s），雙後端 + 並發=2 正常
4c. [x] **連線驗證**：docker logs 顯示 2 個並發請求都 `POST /v1/chat/completions 200 OK`，無 ERROR/connect/timeout → 連線健康
4d. [ ] **確認 Ubuntu 優先**：看 LiteLLM UI（per-deployment 請求數）或 router 級日誌（`LITELLM_LOG=INFO` 的 request_id → deployment），確認 2 請求確定性先落 vllm、overflow 到 lmstudio

5. [x] **關閉 master_key（本地網僅使用者）**：
   - config.yaml 已註解 `# master_key: sk-local-litellm`
   - 重啟容器（不加 `LITELLM_MASTER_KEY` env）：
   ```bash
   docker rm -f litellm
   docker run -d --name litellm --restart unless-stopped \
     --add-host=host.docker.internal:host-gateway \
     -p 4000:4000 \
     -v ./litellm/config.yaml:/app/config.yaml:ro \
     docker.litellm.ai/berriai/litellm:main-latest \
     --config /app/config.yaml
   ```
   - Wenyi 端 `api_key_env: API_KEY` 可保留（proxy 忽略 key），pipe 腳本 `API_KEY=sk-local-litellm` 照常
5. [ ] 若 LM Studio 端 422 失敗 → 看 `state/<book>/events.jsonl` 的 `llm_ask_fallback`（422 不可重試，直接回退預設值）
6. [ ] 修 LM Studio 端 422：Mac M4 上 LM Studio 的 OpenAI 服務 response object 錯誤（模型 huihui-qwen3.8-27b-abliterated-mlx）

## 驗證命令

```bash
# proxy 健康
curl -s -H "Authorization: Bearer sk-local-litellm" http://192.168.50.127:4000/health

# 並發 smoke test
API_KEY=sk-local-litellm uv run python smoke_concurrent.py
```

## 回滾點

- smoke test 是獨立腳本，失敗不影響管線主流程。
- LM Studio 端 422 屬 Mac M4 端問題，回滾 = 在 LM Studio 重載模型或改模型設定。
