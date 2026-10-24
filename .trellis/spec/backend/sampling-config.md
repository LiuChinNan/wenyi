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
- **家族門禁**：擴展鍵（`top_k`/`min_p`/`repetition_penalty`）僅 openai-compatible 家族
  合法；deepseek/openai/openrouter/gemini 配了任一擴展鍵 → config 載入即中文
  ValueError（fail fast，防打真 OpenAI API）。provider 判定須與 factory 歸一化一致
  （`openai_compatible` 底線 vs `-` 連字號別名）。
- **chat_template 能力閘（2026-08-31 補充，oracle P1-2）**：`chat_template` 檔案路徑
  僅 **openai-compatible 家族**（openai-compatible / vllm / ollama / openai）有效；
  其他 provider 配置了 `chat_template` → 載入時 ValueError（fail fast）。
  檔案不存在同樣 ValueError。
- **chat_template 已知限制**：每請求覆蓋未經本機實證（開發機未裝 vllm 包）；
  若伺服器版本過舊不接受 → 備援為啟動參數 `--chat-template <path>`。
  extra_body 中與 `chat_template_kwargs`（reasoning_style=qwen）並存不互踩。

## 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| penalties 超出 [-2,2] / repetition ≤0 / NaN/inf | pydantic ValidationError（中文上下文） |
| sampling 含未知鍵 | `extra="forbid"` 拒絕 |
| 非 openai-compatible 家族配擴展鍵 | 啟動 ValueError（歸一化後判定） |
| `tiers.<name>.sampling`（未包在 options 內） | **靜默丟棄**（覆蓋為 None），採樣不送出 |
| `chat_template` 檔案不存在 | 啟動 ValueError |
| 未配置任何採樣 | 請求不含相關欄位（行為與舊版完全一致） |

## 5. Good/Base/Bad Cases

- **Good**：strong tier 配 Thinking Mode 卡片值、fast tier 配 Instruct 值，
  同一請求頂層+extra_body 各得其所。
- **Base**：完全不配 `llm.sampling` → payload 與歷史版本 byte 等價。
- **Bad**：把 `repetition_penalty` 放頂層發給真 OpenAI API → 400。
- **Bad（靜默，2026-10-26 實證）**：把 `sampling` 寫在 `tiers.<name>.sampling`
  （`options` 的兄弟層級）→ `from_dict` 只讀 `options.sampling`，且
  `config.py:367` `tier["sampling"] = tier_sampling` 會把該值覆蓋成 `None`，
  採樣參數整組丟失且**不報錯**。實際後果：`temperature: 0` 不會送出，
  服務端回退預設（Strata `/props` 為 1.0），表現為「temperature=0 仍不確定」。
  正確寫法：`tiers.<name>.options.sampling`。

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

## 8. Tier 語義與階段歸屬 SSOT（2026-08-28，task `08-28-tier-sampling-split`）

> 主上裁示三組採樣分工。**新增任何 LLM 階段時，先對號入座本表，不得自行發明 tier 歸屬。**
> 防漂移測試：`tests/test_tier_sampling_split.py`（stage→tier 對照斷言）。

| tier | 語義 | thinking / effort | sampling | 承載階段 |
|---|---|---|---|---|
| strong | **G1 生成**（文學產出） | true / medium | temp 1.0, top_p 0.95, top_k 20, min_p 0.0（模型卡） | translate（`assemble/translator.py:66`）、polish（`polisher.py:392`）、title-translate、glossary-refine（術語深度研究：2026-09-19 主上裁決由 fast 升 strong，fast 瞎猜需加強思考） |
| cheap | **G2 判斷/取證** | true / **low**（2026-08-29 二輪：medium 下燒盡率仍 60%，reasoning 8k-48k tok 不吐答案 → 主上裁決降 low + analyzer 對半重投） | temp 0.5, top_p 0.95, top_k 20, min_p 0.0 | 書級 analyzer（`analyzer.py` analyze）、逐章 analyzer、merge ×5（bible/canonical/vote char/vote term/vote style）、review 語義比對（`reviewer.py:86`）、review agent-loop（`review_loop.py:143`）、glossary-review（`glossary_reviewer.py:55`）、extractor（`extractor.py:158/261`）、consistency QA、annotation_aligner |
| fast | **G3/G4 機械** | false | temp 0.3, top_p 0.8, top_k 20 | review-fix（`next_tier_below(review_agent_tier)` 自動降檔）、digest（`synopsis.py`）、backtranslate |

### Convention: 判斷類歸 cheap、機械類歸 fast、生成類歸 strong

- 新階段分類規則：**產出文學正文 → strong；判斷/抽取/歸併/比對 → cheap；機械轉換/摘要/修補 → fast**。
- `reasoning_effort` 全案 **medium**（high 會燒盡 token 預算 → EmptyContentError，實證事故，見 config.yaml 註明）——**禁止調 high**。
- 低溫偏離 Qwen thinking 模型卡（1.0）為刻意取證取穩。**首跑 0.3 實測 12/15 章
  EmptyContentError**（thinking 燒盡預算不吐答案，events 特徵 `len=0 reasoning>0
  fr=stop`）→ 上調 0.5（2026-08-28 主上二次裁決）。重複/退化 → 先查 V5 實書試跑，再考慮回調。
- **Agent 靜默回退必須留痕**：`Agent._ask_json/_ask_text` 吞例外回退 default 前，
  一律發 `llm_ask_fallback` 事件（agent/tier/error_type/reason/reasoning_len 等，
  `agents/base.py _log_fallback`）——否則 EmptyContentError 之類的整包歸零無從排查。

### Common Mistake: knob 與寫死雙改或漏改

- `pipeline.review_agent_tier` 有**兩個**運行時消費者：`review_loop.py:143`（agent-loop 證據/final review）與 `review_fixer.py:261`（`next_tier_below` 機械修補，自動降一檔）。改 knob 兩者同時變。
- 初始語義比對（`reviewer.py:86`，orchestrator.py:4422 驅動）是**寫死** tier，與 knob 無關——歸屬變更時改寫死處即可，**不得**再動 knob 補償（雙改 = 未來改 knob 失效）。
- 新增消費 `review_agent_tier` 的路徑前，先 grep 全部消費點列證據，確認降檔語義仍成立。
- glossary `Refiner` 寫死 strong（`glossary/refiner.py`，2026-09-19 由 fast 升檔），與 `nlp.refine_tier`（僅 NLP 標註子系統，`nlp/refine.py:276`）**無關**——兩個「refine」名字相近但歸屬獨立，勿混淆。
