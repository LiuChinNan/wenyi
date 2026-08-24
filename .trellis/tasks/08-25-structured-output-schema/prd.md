# LLM 層支援 JSON Schema 結構化輸出（vLLM 最佳實踐對齊）

## Goal

讓 LLM 呼叫可選攜帶 JSON Schema，使支援的 provider（vLLM ≥0.12、OpenAI、Gemini）以文法級約束強制輸出結構；不支援的 provider 自動降級為現有 `json_object` + prompt 提示，行為不變。消除「合法 JSON 但結構錯誤」這一類 JsonParseError 失敗。

## 背景證據

- 2026-08-25 驗證（見 `research/vllm-structured-outputs.md`）：repo 目前唯一機制是 `response_format={"type":"json_object"}` + prompt 注入，符合 vLLM 基線最佳實踐但無 schema 約束。
- vLLM `json_object` 只保證合法 JSON object，不保證欄位結構；`json_schema` response_format 受 xgrammar 文法強制。
- 舊 `guided_json` 已於 vLLM v0.12.0 移除，不得採用。

## Requirements

- R1：`LLMClient.complete` / `complete_json` 新增可選 `schema` 參數（JSON-schema dict）；向後完全兼容，不傳時行為不變。
- R2：provider 能力分級：
  - 支援 schema：vllm、openai → 發 `response_format={"type":"json_schema",...}`；
  - gemini → 映射到 `GenerateContentConfig.response_schema`；
  - 不支援（deepseek/ollama/openrouter/openai-compatible 預設）→ 降級為 `json_object` + 將 schema 摘要注入 prompt 指令。
- R3：降級必須在發請求前依能力決定（不做錯誤後重試降級），並記錄 warning 日誌。
- R4：`Agent._ask_json` 新增可選 `schema` 參數並透傳；本任務不改任何 agent 呼叫點的業務邏輯（具體 agent 採用 schema 屬後續任務）。
- R5：fake provider 接受 schema 參數以便測試。
- R6：遵守 LLM 輸出保護原則——schema 約束只影響生成過程，不新增任何對輸出的長度丟棄。

## 不做什麼

- 不為各 agent（analyzer/glossary/reviewer 等）編寫與接入具體 schema（後續獨立任務）。
- 不改動重試策略（408/409/429/5xx 規則不變）。
- 不做舊版 vLLM（<0.12）的 `guided_json` 兼容路徑。
- 不引入 pydantic model → schema 的自動轉換 API（呼叫方直接給 dict；pydantic 呼叫方可自行 `.model_json_schema()`）。

## Acceptance Criteria

- [ ] `uv run pytest tests/ -k llm` 全綠；新增測試覆蓋：
  - [ ] vllm/openai + schema → 請求體含 `json_schema` response_format
  - [ ] deepseek + schema → 仍為 `json_object` 且 prompt 含 schema 提示
  - [ ] 不傳 schema → 請求體與現狀逐位元組等價（回歸保護）
  - [ ] fake provider 接受 schema
  - [ ] `_ask_json(schema=...)` 透傳生效
- [ ] `uv run ruff check .` 通過
- [ ] Gemini 路徑有單元測試（mock google-genai），schema 正確映射 `response_schema`
