# 技術設計：JSON Schema 結構化輸出

## 邊界與資料流

```
Agent._ask_json(schema=...)
  └─ LLMClient.complete_json(schema=...)
       └─ LLMClient.complete(..., schema=...)        # base.py 抽象簽名擴充
            ├─ OpenAICompatibleClient（vllm/openai → json_schema）
            │     └─ base_request_kwargs(..., schema=schema)
            ├─ DeepSeek/Ollama/OpenRouter/通用 openai-compatible
            │     └─ 能力閘門：降級 json_object + prompt 注入 schema 摘要
            └─ GeminiClient.complete
                  └─ config_kwargs["response_schema"] = schema
```

## 契約變更

### base.py
```python
def complete(self, messages, *, tier="strong", json_mode=False,
             max_tokens=None, stage=None, schema: dict[str, Any] | None = None) -> str
def complete_json(self, messages, *, tier="strong", max_tokens=None,
                  stage=None, schema: dict[str, Any] | None = None) -> Any
```
- `schema` 不為 None 時隱含 `json_mode=True`（complete 內部統一：`json_mode = json_mode or schema is not None`）。
- `complete_json` 直接透傳 `schema`。
- 所有 provider 的 `complete` 簽名同步加 `schema: dict | None = None` kwarg（不支援者忽略或走降級路徑）。

### _openai_compatible.py — 唯一改動熱點
`base_request_kwargs(model, messages, *, json_mode, schema=None)`：

1. 新增能力宣告：模組級常量或 provider 類屬性
   ```python
   class OpenAICompatibleClient(LLMClient):
       supports_json_schema: bool = False   # VLLMClient / OpenAIClient 覆寫 True
   ```
2. `schema is not None and self.supports_json_schema`：
   ```python
   kwargs["response_format"] = {
       "type": "json_schema",
       "json_schema": {"name": stage or "response", "schema": schema},
   }
   ```
   （OpenAI strict mode 不啟用——strict 要求所有欄位 required，對現有寬鬆 prompt 是破壞性收緊；vLLM 忽略 strict 欄位。）
3. 否則（不支援 + 有 schema）：維持 `json_object`，並把 schema 以緊湊 JSON 字串追加到 `_JSON_MODE_INSTRUCTION` 後：
   `"Output must be valid json conforming to this schema: {...}"`。發 warning 日誌一次。
4. prompt 注入邏輯復用現有雙保險路徑，僅替換指令字串內容。

### gemini.py
- `json_mode` 分支擴充：
  ```python
  if json_mode:
      config_kwargs["response_mime_type"] = "application/json"
      if schema is not None:
          config_kwargs["response_schema"] = schema
  ```
- Gemini response_schema 只支援 OpenAPI 子集；不做轉換與容錯包裝（呼叫方責任），文檔於 docstring 註明。

### fake.py
- 接受並記錄 `schema` kwarg（存到最近請求供斷言），行為不變。

### agents/base.py
- `_ask_json(prompt, ..., schema: dict | None = None)` → `complete_json(schema=schema)`。無 default 回退語義不變。

## 取捨

| 決策 | 理由 | 放棄的替代 |
|---|---|---|
| 能力閘門在發請求前 | 400 非 retryable，事後降級需重試且浪費 token | 錯誤觸發降級重試 |
| 不開 OpenAI strict mode | strict 強制全欄位 required + additionalProperties false，改變現有輸出形狀 | strict |
| openrouter/openai-compatible 預設不支援 | 未知後端網關，保守降級零風險；未來可加 config 開關 | 預設開啟 |
| dict 而非 pydantic 入參 | 層間契約保持純資料，避免 llm 層依賴具體業務模型 | pydantic 泛型 |

## 兼容性與回滾

- 純增量 kwarg，全部預設 None → 不傳時請求體與現狀等價（測試鎖定）。
- 回滾 = revert 單一 commit 系列；無持久化格式、無 state 遷移。

## 版本注意

- vLLM ≥0.12 才支援 `json_schema` response_format；舊部署會 400——由使用者升級 vLLM 解決，本倉不做雙路徑。

## 未決驗證項（不阻塞本任務）

- xgrammar 對 `minItems`/`maxItems`（含釘死等長 `minItems==maxItems==N`）的支援度：[INFERRED] HIGH 支援，librarian 查證 session 失敗，無實證。影響：polish 批次等長契約能否靠 schema 強制。後續接入任務前必須實測確認。
- Gemini `response_schema` 為 OpenAPI 子集，[COMMON] 很可能忽略 `minItems`/`maxItems` → Gemini 路徑不承諾陣列長度約束。
