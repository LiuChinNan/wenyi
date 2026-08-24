# Structured Output（JSON Schema 約束）

> 2026-08-25 新增：LLM 層支援可選 `schema` kwarg，vLLM/OpenAI 走文法級約束，其餘 provider 降級 prompt 提示。

## 契約

```python
client.complete(messages, ..., schema={"type": "object", ...})   # schema 隱含 json_mode
client.complete_json(messages, ..., schema=...)                  # 解析後回傳
agent._ask_json(prompt, ..., schema=...)                         # Agent 層透傳
```

- 入參為 JSON-schema **dict**；pydantic 呼叫方自行 `.model_json_schema()`。
- 不傳 `schema` → 請求體與歷史行為逐位元組等價（回歸測試鎖定，`tests/test_llm.py`）。

## Provider 能力表

| Provider | 機制 | 出處 |
|---|---|---|
| vllm、openai | `response_format={"type":"json_schema","json_schema":{"name","schema"}}`（`supports_json_schema=True`） | `_openai_compatible.py` |
| gemini | `GenerateContentConfig.response_schema`（僅 OpenAPI 子集，**不保證 minItems/maxItems**） | `gemini.py` |
| deepseek / openrouter / ollama / 通用 openai-compatible | 降級：`json_object` + prompt 注入 schema 摘要 + warning 日誌 | 同上 |

## 禁止事項

- **禁用 `guided_json`**：vLLM v0.12.0 已移除；現行 API 是 `response_format json_schema` 或 `extra_body={"structured_outputs":{"json":...}}`。
- **不開 OpenAI strict mode**：strict 強制全欄位 required，屬破壞性收緊。
- **不做錯誤後降級重試**：能力閘門在發請求前判定（400 非 retryable）。

## 未決驗證項

- xgrammar 對 `minItems/maxItems`（含釘死等長）支援度未實測——polish 批次等長契約若要靠 schema 強制，接入前必須先實測。
