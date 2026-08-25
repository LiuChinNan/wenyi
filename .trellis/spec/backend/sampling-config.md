# Sampling Config — 採樣參數配置透傳 vLLM

> 2026-08-25 定型（任務 `08-25-sampling-config-passthrough`）。研究依據：vLLM
> stable `SamplingParams` 文檔（lib-3）+ Qwen3.5-27B 模型卡（主上提供）。

---

## 1. Scope / Trigger

- 觸發：新增/修改 `llm.sampling`、tier 採樣覆蓋、chat template 覆蓋、
  或新增 provider 需要接採樣鏈時，必讀本契約。

## 2. Signatures

```python
# config.py
class SamplingConfig(BaseModel):   # 七鍵 + 範圍 Field + extra="forbid"
    temperature: float | None      # [0, 2]
    top_p: float | None            # (0, 1]
    top_k: int | None              # >= 0
    min_p: float | None            # [0, 1]
    presence_penalty: float | None # [-2, 2]
    frequency_penalty: float | None# [-2, 2]
    repetition_penalty: float | None # > 0, allow_inf_nan=False

class LLMConfig:
    sampling: SamplingConfig | None          # 全域
    chat_template: str | None                # 檔案路徑；載入時讀入 chat_template_content
class TierConfig:
    sampling: SamplingConfig | None          # 從 options.sampling 抽取，逐鍵覆蓋全域

# providers/openai_compatible.py
def build_request_kwargs(..., tier_sampling, global_sampling, chat_template_content)
```

## 3. Contracts

| 鍵 | 傳遞位置 | 依據 |
|---|---|---|
| `temperature` / `top_p` / `presence_penalty` / `frequency_penalty` | 請求**頂層** | OpenAI 標準欄位 |
| `top_k` / `min_p` / `repetition_penalty` / `chat_template` | **extra_body** | vLLM 擴展（OpenAI client 不認頂層） |

- **合併序**：顯式 `complete(...)` 參數 > tier `options.sampling` > `llm.sampling`
  > 不傳（吃服務端預設——vLLM 會套 HF generation_config.json）。tier 是逐鍵覆蓋，
  非整 dict 替換。
- **家族門禁**：擴展鍵僅 openai-compatible 家族合法；deepseek/openai/openrouter/gemini
  配了任一擴展鍵 → config 載入即中文 ValueError（fail fast，防打真 OpenAI API）。
  provider 判定須與 factory 歸一化一致（`openai_compatible` 底線 vs `-` 連字號別名）。
- **chat_template 已知限制**：每請求覆蓋未經本機實證（開發機未裝 vllm 包）；
  若伺服器版本過舊不接受 → 備援為啟動參數 `--chat-template <path>`。
  extra_body 中與 `chat_template_kwargs`（reasoning_style=qwen）並存不互踩。

## 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| penalties 超出 [-2,2] / repetition ≤0 / NaN/inf | pydantic ValidationError（中文上下文） |
| sampling 含未知鍵 | `extra="forbid"` 拒絕 |
| 非 openai-compatible 家族配擴展鍵 | 啟動 ValueError（歸一化後判定） |
| `chat_template` 檔案不存在 | 啟動 ValueError |
| 未配置任何採樣 | 請求不含相關欄位（行為與舊版完全一致） |

## 5. Good/Base/Bad Cases

- **Good**：strong tier 配 Thinking Mode 卡片值、fast tier 配 Instruct 值，
  同一請求頂層+extra_body 各得其所。
- **Base**：完全不配 `llm.sampling` → payload 與歷史版本 byte 等價。
- **Bad**：把 `repetition_penalty` 放頂層發給真 OpenAI API → 400。

## 6. Tests Required

- `tests/test_llm.py::TestSamplingConfigPassthrough`：七鍵範圍邊界、未知鍵拒絕、
  NaN/inf 拒絕、別名歸一門禁、chat_template 讀檔、tier 逐鍵覆蓋全域、
  payload 分路斷言（頂層 vs extra_body）、未配置無欄位、與 chat_template_kwargs 並存。

## 7. Wrong vs Correct

### Wrong

```python
# 擴展參數放頂層 kwargs——真 OpenAI API 直接 400；vLLM 也可能被中間層剝掉
kwargs["repetition_penalty"] = 1.1
```

### Correct

```python
# 標準欄位頂層、vLLM 擴展進 extra_body，與 chat_template_kwargs 合流
kwargs["temperature"] = 1.0                    # OpenAI 標準
extra_body.setdefault("chat_template_kwargs", {})
extra_body["repetition_penalty"] = 1.1         # vLLM 擴展
extra_body["top_k"] = 20
```

## Qwen3.5-27B 官方基準（模型卡實證，寫入 config.yaml 註釋）

- **Thinking Mode**（strong tier）：`temperature=1.0, top_p=0.95, top_k=20,
  min_p=0.0, presence_penalty=0.0, repetition_penalty=1.0`
- **Instruct Mode**（fast tier）：`temperature=0.7, top_p=0.80, top_k=20,
  min_p=0.0, presence_penalty=1.5, repetition_penalty=1.0`

段落複製仍復發時第一旋鈕 = 升 thinking 的 `presence_penalty`（對卡片基準的
刻意偏離，需實測驗證）。`no_repeat_ngram_size` 在 vLLM v1 不存在，勿尋找。
