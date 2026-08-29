# vLLM Structured Outputs 研究結論（2026-08-25）

來源：@librarian，官方 stable docs + vLLM 原始碼確認。
- stable docs: https://docs.vllm.ai/en/stable/features/structured_outputs/
- 原始碼：vllm/entrypoints/openai/engine/protocol.py、vllm/config/structured_outputs.py、vllm/v1/structured_output/backend_xgrammar.py

## 版本邊界
- `guided_json` / `guided_regex` / `guided_choice` / `guided_grammar` 已於 **v0.12.0 移除**。
- 現行方式：`extra_body={"structured_outputs": {"json": <schema>}}`（另有 regex/choice/grammar/structural_tag）。
- 標準 OpenAI `response_format={"type":"json_schema","json_schema":{"name":...,"schema":...}}` **受支援**（內部映射為 structured_outputs）。

## json_object 行為
- 映射為 `StructuredOutputsParams(json_object=True)`；xgrammar 編譯為 `{"type":"object"}` 文法，**強制合法 JSON object 但不約束欄位結構**。
- 文檔 tip：prompt 中提示 schema 與填法可顯著改善結果。

## 後端
- `StructuredOutputsBackend = auto | xgrammar | guidance | outlines | lm-format-enforcer`；預設 auto，文檔推薦 xgrammar 或 guidance。
- server 參數：`--structured-outputs-config.backend <backend>`；選項含 `disable_any_whitespace`、`disable_additional_properties`、`enable_in_reasoning`（Qwen3 Coder 推理模式需 True）。
- 「disable fallback」參數不存在於現行 config（unconfirmed 說法）。

## extra_body + openai client
- 官方範例即用 openai python client + `extra_body` 傳遞 vLLM 專屬參數（online_serving 文檔明言支援）。

## 其他 provider 能力（規劃用）
- OpenAI 官方 API：支援 `json_schema` response_format（strict mode）。[KNOWN]
- DeepSeek 官方 API：僅 `json_object`，不支援 `json_schema`。[COMMON，實作時以官方文檔複核]
- OpenRouter：支援 `json_schema` response_format。[COMMON，保守起見預設關閉亦可]
- Gemini google-genai：`GenerateContentConfig.response_schema` 支援 dict/pydantic，但僅支援 OpenAPI schema 子集。[KNOWN]
