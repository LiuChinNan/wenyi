# Design — strata provider migration

## 邊界與職責

- 新增一支 provider 模組，**不改**既有 `openai_compatible.py` 的請求組裝邏輯：
  strata 與 vLLM 的差異只有「預設端點、金鑰政策、json_schema 能力」三項，
  其餘（tier 解析、sampling 透傳、extra_body、replay、in-flight）全部沿用。
- 因此 `StrataClient` 是薄子類，不複製邏輯，避免雙源漂移。

```
config.yaml ──> Config ──> factory.build_client ──> StrataClient
                                                      └─ OpenAICompatibleClient
                                                           └─ OpenAICompatibleBaseClient
```

## 契約

### `StrataClient`

| 屬性 | 值 | 依據 |
|---|---|---|
| `provider_name` | `"Strata"` | 錯誤訊息可讀性 |
| `default_base_url` | `http://localhost:18001/v1` | 現行部署 |
| `default_api_key_env` | `STRATA_API_KEY` | 主上指定 |
| `requires_api_key` | `True` | `/v1/models` 無 key 回 authentication_error |
| `supports_json_schema` | `True` | 實測 `response_format: json_schema` strict 生效 |

`cfg.api_key_env` 仍可覆寫 `default_api_key_env`（沿用基底類行為），
但 `requires_api_key=True` 意味著空金鑰必失敗——這是刻意 fail-loud。

### reasoning 映射（2026-10-26 更正 — 前一版設計有誤）

`reasoning_style: openai` 之下，`_reasoning_body` 送
`kwargs["reasoning_effort"] = effort if thinking else "none"`。

**實測結論：`reasoning_effort` 的 low/medium/high 在 Strata 上沒有可觀測差異，
唯一可靠的控制是「開／關」。**

證據一（同一 prompt，各 3 次，temperature=0，max_tokens=2000）：
reasoning 字元數中位數 — `none`=0、`low`=420、`medium`=394、`high`=430、
未設置=430。low/medium/high 與「未設置」同級，僅 `none` 有別。

證據二（固定 effort=high，變 max_tokens=1000/2000/4000/8000）：
reasoning 字元數 428–430 幾乎不變 → thinking 深度不由 max_tokens 放大。

證據三（Strata 服務端日誌）：
`thinking limited to 1488 of max_tokens 2000 so the answer has room`
（`answer_room: false` 可關此保護）— thinking 上限是服務端由 `max_tokens`
扣除 answer reserve 推得，並非由 `reasoning_effort` 控制。

→ 因此 tier 設計以 **thinking on/off** 為唯一硬開關：

| tier | thinking | 實測效果 |
|---|---|---|
| strong | true | 會思考（深度由服務端上限決定） |
| cheap | true | 同上；`reasoning_effort` 值不影響輸出 |
| fast | false | `reasoning_effort=none` → reasoning 0，content 正常 |

`reasoning_effort` 仍保留在 config 作為意圖註記，但**不得**在文件或註解中
宣稱它能分級 —— 那與實測不符。若日後 Strata 接上該欄位，需重測後再改本節。


## 風險與取捨

1. **Context 8192（原 180000）— 最高風險**
   - 現行 `segment.max_chars_per_batch: 1800` ＋ `rolling_context_segments: 6`
     ＋ glossary 注入，長章可能超限。
   - 超限不會拋錯，而是回 `content: null`（靜默失敗），最難查。
   - 對策：`max_tokens` 下修（≤4096）、批次字元數下修、`rolling_context_segments`
     下修；並在 implement 步驟以真機長文驗證。
2. **`max_tokens: 100000` 會被靜默 clamp**：不報錯、不提示，故必須顯式下修，
   避免 ledger 計算（`clamp_output_tokens`）基於錯誤上限。
3. **金鑰政策**：只用 `STRATA_API_KEY`。不改 `LLMConfig` 增加字面 `api_key`
   欄位——那會讓「把 key 寫進 tracked yaml」變成技術上可行，增加誤用風險。
4. **相容性**：`provider: vllm` / `openai-compatible` 分支保留不動，
   可隨時切回（回滾＝改 yaml 兩行）。

## 回滾

- 單一 commit 範圍內：`config.yaml` 的 `provider`/`base_url`/`reasoning_style`/
  `tiers.*.model`/`max_tokens` 改回原值即恢復 vLLM 路徑；
  `strata.py` 與 factory 分支留存不影響舊路徑（惰性 import）。
