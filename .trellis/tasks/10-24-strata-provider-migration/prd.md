# migrate config.yaml + provider to strata

## Goal

把 Wenyi 的預設 LLM 後端從「openai-compatible + Qwen3.5-27B @ vLLM」遷移到
Strata 服務（llama.cpp 系，`SC117-Qwen3.8-Flash-Next-IQ3_S`），新增 `strata`
provider 類別，並讓 reasoning 檔位（low/medium/high/none）真正生效。

## Requirements

- 新增 `trans_novel/llm/providers/strata.py`：`StrataClient` 繼承
  `OpenAICompatibleClient`；`provider_name="Strata"`、
  `default_base_url="http://localhost:18001/v1"`、
  `default_api_key_env="STRATA_API_KEY"`、`requires_api_key=True`、
  `supports_json_schema=True`（實測 json_schema/json_object 均生效）。
- `factory.build_client` 支援 `provider: strata`，未知 provider 的錯誤訊息同步更新。
- 根 `config.yaml` 遷移：
  - `provider: strata`、`base_url: http://localhost:18001/v1`、
    `api_key_env: STRATA_API_KEY`
  - `reasoning_style: openai`（見 Constraints：`qwen` 風格的巢狀 effort 被 server 忽略）
  - 三檔 `tiers.*.model` 皆 `SC117-Qwen3.8-Flash-Next-IQ3_S`
  - `max_tokens` 對齊 8192 ctx（現值 100000 會被靜默 clamp）
- 金鑰只經環境變數 `STRATA_API_KEY` 注入，**不得**寫入任何 git-tracked 檔案。
- 不改變既有管線語意（review/polish/glossary 等開關照舊）。

## Constraints（實測證據，2026-10-26）

- **Reasoning 控制（2026-10-26 更正，前一版結論有誤）**

  | 送法 | 觀測 | 結論 |
  |---|---|---|
  | 頂層 `reasoning_effort: none` | reasoning 0（4 tok） | 可靠關閉 |
  | 頂層 low / medium / high | 420 / 394 / 430 字元（各 3 次中位數） | **無分級效果** |
  | 未設（預設） | 430 字元 | 與 high 同級 |
  | `max_tokens` 1000→8000（effort=high） | 428–430 字元 | 深度不隨此放大 |
  | `chat_template_kwargs.enable_thinking: false` | 0 | 可關閉 |

  服務端日誌證實：`thinking limited to 1488 of max_tokens 2000 so the answer
  has room`（`answer_room: false` 可關此保護）→ thinking 上限由服務端依
  `max_tokens` 扣 reserve 決定，非由 `reasoning_effort` 控制。
  **可行槓桿只有「思考開／關」**，須用 `reasoning_style: openai`（頂層欄位）。
- **Context**：`/props` 觀測值會變動（曾見 8192，遠端調整後為 100000）。
  因 `cfg.max_tokens` 是「輸入＋輸出」總帳（`base.py` `_ledger_tokens`），
  它必須**對齊當時的 n_ctx**；遠端調 ctx 後須同步改 `config.yaml`，
  否則 ledger 與實際窗口不一致（過小浪費、過大則請求被截斷）。
- **靜默空回應**：輸入超長或 `max_tokens` 被 reasoning 吃光時，server 回
  HTTP 200 且 `message.content: null`（僅 `reasoning_content`），不報錯。
  Strata 日誌顯示 thinking 會被扣 reserve（`answer_room`），故 fast 檔關 thinking
  即為此風險的主要緩解。
- Strata 是 llama.cpp 系（`/props` slots、`/health service: strata`），非 vLLM；
  vLLM 專屬欄位（如 `chat_template` 全量字串）不保證接受。

## Acceptance Criteria

- [x] `provider: strata` 可建構 `StrataClient`，base_url/api_key_env/
      requires_api_key/supports_json_schema 均符合（`tests/test_llm_strata.py` 7 案）。
- [x] 未設 `STRATA_API_KEY` 時 `validate_credentials()` fail-loud 並指名環境變數。
- [x] reasoning 控制釐清（見 Constraints）：**只有思考開／關有效**，
      low/medium/high 無分級效果；thinking 預算由服務端依 `max_tokens` 扣 reserve 決定。
- [x] `pytest tests/ -m "not slow"` 全綠（2054 passed；+7 新 provider 測試）。
- [x] 真機驗證：`StrataClient` 對 strata 完成呼叫，strong/fast 兩檔皆回非空 content；
      960 字長輸入 → 888 字輸出，無靜默 null。
- [x] zh_TW smoke 改走 strata provider 後 19 案連兩次全綠（temperature=0）。
- [x] `git grep sk-strata`（排除 .md）為空：金鑰不入版控。

## 執行期發現（2026-10-26，值得留檔）

1. **`tiers.<name>.sampling` 會被靜默丟棄**：`config.py:364` 只讀
   `options.sampling`，且第 367 行 `tier["sampling"] = tier_sampling`
   會覆蓋 tier 層級的值。寫在 tier 層級＝相等於沒寫（temperature 不送，
   服務端回退預設 1.0，造成看似「temperature=0 仍不確定」的假象）。
   → 正確寫法是放進 `options.sampling`。
2. **本次 flakiness 的真因就是上面第 1 點**，不是模型隨機性、也不是
   max_tokens 大小：修正後同一 prompt 連跑兩次 19 案全綠；raw HTTP 對照亦顯示
   temp=0 下 6/6 一致。
3. Strata 日誌另證：`max_tokens` 超過 ctx 會被服務端縮短
   （`max_tokens 99941 shortened to 99925`），且 `"fit_max_tokens": false`
   時超長請求直接回 400 而非靜默截斷。
