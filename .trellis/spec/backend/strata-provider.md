# Strata Provider — 本地 llama.cpp 系服務契約

> 2026-10-26 新增（任務 `10-24-strata-provider-migration`）。實測依據：Strata
> `/props`、`/health`、`/v1/chat/completions` 行為 + 服務端 console 日誌
> （`thinking limited to N of max_tokens M`、`max_tokens X shortened to Y`）。

---

## 1. Scope / Trigger

觸發（任一即必讀本檔）：

- 修改 `llm.provider: strata`、Strata 端點、金鑰環境變數。
- 調整 `thinking` / `reasoning_effort` / `max_tokens` / ctx 對齊。
- 新增或改動 llama.cpp 系 provider（Strata 為 `/props` slots API，
  **不是 vLLM**，勿套 vLLM 專屬假設）。
- 排查「temperature=0 仍不確定」「content 空但 HTTP 200」這兩類症狀。

---

## 2. Signatures

```python
# trans_novel/llm/providers/strata.py
class StrataClient(OpenAICompatibleClient):
    supports_json_schema = True
    DEFAULT_BASE_URL = "http://localhost:18001/v1"
    DEFAULT_API_KEY_ENV = "STRATA_API_KEY"
    requires_api_key = True          # 無 key 即 fail-loud
```

```python
# trans_novel/llm/factory.py
build_client(config)   # provider == "strata" → StrataClient(config.llm)
```

```yaml
# config.yaml（實測可用的最小形狀）
llm:
  provider: strata
  base_url: http://localhost:18001/v1
  api_key_env: STRATA_API_KEY
  reasoning_style: openai      # 必須；見 §3 reasoning
  max_tokens: 100000           # = 服務端 n_ctx（總帳），見 §3 ledger
  tiers:
    strong:
      model: SC117-Qwen3.8-Flash-Next-IQ3_S
      options:
        thinking: true
        reasoning_effort: medium     # 分級無效，僅文件意圖（§3）
        sampling: {temperature: 1.0} # 必須在 options 內（§4）
```

---

## 3. Contracts

### 3.1 連線與金鑰

| 項 | 值 | 依據 |
|---|---|---|
| 端點 | `http://localhost:18001/v1` | 現行部署 |
| 金鑰 | env `STRATA_API_KEY` | `/v1/models` 無 key → `authentication_error` |
| `requires_api_key` | `True` | `_openai_compatible.py:211-217` fail-loud |
| `supports_json_schema` | `True` | 實測 strict schema 生效（§5 Good） |

金鑰**只走 env**。`LLMConfig` 刻意不提供字面 `api_key` 欄位——那會讓把金鑰
寫進 git-tracked `config.yaml` 變成技術上可行。

> **Warning（2026-10-27 實測）**：本機 `STRATA_API_KEY` 只寫在 `~/.bash_profile`
> （interactive bash 才 source）。非互動 shell（agent 工具 shell、`uv run` 直接跑）
> **取不到**，腳本會死在 `validate_credentials` 的 `RuntimeError`。
> 前置写法：`export $(grep -h "^export STRATA_API_KEY" ~/.bash_profile | head -1)`。
> 倉庫無 `.env` 檔，勿假設 `.env`  fallback 存在。

### 3.2 reasoning：只有「開／關」有效

必須 `reasoning_style: openai`。此風格送**請求頂層** `reasoning_effort`：
`thinking=True` → 該值；`thinking=False` → `"none"`。

實測（同一 prompt、各 3 次、temperature=0）：reasoning 字元數中位數
`none`=0、`low`=420、`medium`=394、`high`=430、未設置=430。

- **low/medium/high 無分級效果**，與「未設置」同級；只有 `none` 有別。
- 服務端日誌 `thinking: 82 of budget 74945 (max 99926)` 顯示 thinking 預算
  由服務端依 `max_tokens` 扣 answer reserve 推得（約 75%），
  且日誌從未出現 `reasoning_effort` → 該欄位被靜默忽略。
- `chat_template_kwargs.enable_thinking: false`（`reasoning_style: qwen` 的路徑）
  同樣可關閉，但**無法分級**，故 strata 不用 qwen 風格。

→ tier 設計只以 `thinking` 為硬開關；`reasoning_effort` 保留為意圖註記，
**不得**在文件或註解宣稱它能分級。

### 3.3 `llm.max_tokens` 是「總帳」不是「輸出上限」

`base.py:175-179` 取值順序：`ledger = cfg.max_tokens`，呼叫
`clamp_output_tokens(max_tokens, est_input, ledger)`：

- 顯式 `complete(max_tokens=N)` → 要求 `ledger − est_input ≥ N`，否則 fail-loud。
- `None` → 回 `ledger − est_input`；若 `< CLAMP_FLOOR(4096)` → fail-loud。

`_openai_compatible.py:179` 另有 `effective_max_tokens = max_tokens or cfg.max_tokens`
（輸出預設值）。

→ `cfg.max_tokens` 必須 **≈ 服務端 n_ctx**，且 `n_ctx − est_input ≥ 4096`。
Strata 的 `n_ctx` 會被遠端調整（曾觀測 8192 → 100000）；改 ctx 後必須同步改
`config.yaml`，否則總帳與真實窗口漂移。

---

## 4. Validation & Error Matrix

| 條件 | 行為 | 出處 |
|---|---|---|
| 未設 `STRATA_API_KEY` | `RuntimeError: 未设置环境变量 STRATA_API_KEY（Strata API key）` | `_openai_compatible.py:211-217` |
| `sampling` 寫在 `tiers.<name>.sampling`（options 外） | **靜默丟棄**（`config.py:364` 只讀 `options.sampling`，`:367` 覆寫為 None）→ 採樣不送出，服務端回退預設 `temperature 1.0` | `config.py:362-368` |
| `max_tokens` > ctx | 服務端縮短（日誌 `max_tokens 99941 shortened to 99925`）；`fit_max_tokens: false` 時改回 **400** | Strata 日誌 |
| 輸入超 ctx | HTTP **200** 但 `message.content: null`（僅 `reasoning_content`），不拋錯 | 實測 |
| reasoning 吃光輸出預算 | 同上（`content: null`） | 實測 |
| 非兼容家族配擴展採樣鍵 | 啟動 `ValueError` | `config.py:406-419` |

---

## 5. Good / Base / Bad Cases

- **Good**：`options.sampling.temperature: 0` → 請求帶 `temperature`，
  同 prompt 連跑 6 次輸出 6/6 一致。
- **Base**：不配 `sampling` → payload 與歷史等價，服務端用 `/props` 預設
  （Strata 為 `temperature 1.0`、`top_p 0.95`、`top_k 20`）。
- **Bad**：`sampling` 寫在 tier 層級 → 靜默丟棄、無 `temperature`、
  表現為「temperature=0 仍不確定」。**此症狀曾被誤判為模型隨機性。**
- **Bad**：`max_tokens` 遠大於 n_ctx 且 `fit_max_tokens: false` → 400。

---

## 6. Tests Required

`tests/test_llm_strata.py`（離線，fake 無網路）：

| 斷言點 | 期望 |
|---|---|
| `build_client(provider="strata")` | `isinstance(..., StrataClient)` |
| 預設值 | `base_url == "http://localhost:18001/v1"`、`api_key_env == "STRATA_API_KEY"`、`requires_api_key is True`、`supports_json_schema is True` |
| 空環境 `validate_credentials()` | `assertRaisesRegex(RuntimeError, "STRATA_API_KEY")` |
| `api_key_env` 覆寫 | 生效 |
| 未知 provider 訊息 | 含 `strata` |

真機（`GLIMMER/STRATA_*` env，`-m slow`）：

| 斷言點 | 期望 |
|---|---|
| `tests/test_glimmer_zhtw_smoke.py` 19 案 | zh 15 + ja 4 全綠，連跑兩次一致 |
| `thinking=False` | `content` 非空、reasoning 為 0 |
| 長輸入（~960 字） | `content` 非 `null` |

---

## 7. Wrong vs Correct

### Wrong

```yaml
tiers:
  strong:
    model: SC117-Qwen3.8-Flash-Next-IQ3_S
    sampling: {temperature: 0.0}     # ❌ tier 層級：被靜默丟棄
    options:
      thinking: true
```

### Correct

```yaml
tiers:
  strong:
    model: SC117-Qwen3.8-Flash-Next-IQ3_S
    options:
      thinking: true
      sampling: {temperature: 0.0}   # ✅ 必須在 options 內
```

### Wrong

```yaml
llm:
  reasoning_style: qwen              # ❌ 巢狀 chat_template_kwargs，strata 不分級
  max_tokens: 4096                   # ❌ 當成「輸出上限」→ 總帳不足，CLAMP_FLOOR 觸發
```

### Correct

```yaml
llm:
  reasoning_style: openai            # ✅ 頂層 reasoning_effort
  max_tokens: 100000                 # ✅ = n_ctx（總帳），並留 ≥4096 給輸出
```

---

## Related

- 採樣透傳分路與家族門禁：`sampling-config.md`
- 結構化輸出能力表：`structured-output.md`
- 截斷 / `content: null` 類風險：`error-handling.md`、`llm-output-preservation.md`
