# PRD：採樣參數配置透傳 vLLM

## 為什麼做（Why）

Qwen3.5-27B（thinking）長文翻譯出現段落複製退化（實證：polish_errors.jsonl 22:54
記錄的三連重複）。需要能從 config.yaml 調整採樣參數（temperature/top_p/懲罰類）
對抗重複，並支援 chat template 覆蓋。目前代碼無任何採樣參數透傳——全部吃服務端
預設（vLLM 會套 HF generation_config.json）。

研究依據（lib-3，vLLM stable 文檔）：OpenAI 標準欄位走請求頂層；vLLM 擴展
（top_k/repetition_penalty/min_p）經 extra_body；`no_repeat_ngram_size` v1 不存在。

## 要改什麼（What）

1. **config schema**（`trans_novel/config.py`）：
   - 新增 `llm.sampling`：可選鍵 `temperature`、`top_p`、`top_k`、`min_p`、
     `presence_penalty`、`frequency_penalty`、`repetition_penalty`
     （範圍校驗按 vLLM 文檔：penalties [-2,2]、repetition_penalty>0、top_p∈(0,1]）
   - 新增 `llm.chat_template`：可選，指向 chat template 檔案路徑（jinja 字串讀入）
   - tier 級覆蓋：`llm.tiers.<tier>.options.sampling` 可選 dict，逐鍵覆蓋全域
2. **provider 透傳**（`llm/providers/_openai_compatible.py`）：
   - 合併順序：顯式參數 > tier sampling > 全域 sampling > 不傳（吃服務端預設）
   - 分路：`temperature/top_p/presence_penalty/frequency_penalty` → 請求頂層；
     `top_k/min_p/repetition_penalty/chat_template` → extra_body（與既有
     chat_template_kwargs 並存不互踩）
   - **家族門禁**：擴展欄位僅 openai-compatible 家族發送；deepseek/openai/
     openrouter 等其他 provider 配了擴展鍵 → 啟動時 config 校驗報錯（fail fast，
     防止對真 OpenAI API 發送非法欄位）
3. **chat_template 驗證步驟**：實現時先核對本機 vLLM 版本的
   ChatCompletionRequest 是否接受每請求 `chat_template` 欄位（查已裝 vllm 包源碼）；
   支援則透傳，不支援則改為僅文檔建議伺服器端 `--chat-template` 並在 config
   註釋說明——兩種結局都要寫進回報。

## 不做什麼（Not）

- 不動 Gemini provider（無需求案例）。
- 不加 `no_repeat_ngram_size`/`best_of`（v1 已不存在）。
- 不做 seed/n/stream 等無關欄位。
- 不自動調參——只提供管道；具體數值由主上配置（建議值見下方備註）。

## 官方建議配置（模型卡實證，主上提供）

Qwen3.5-27B 模型卡原始值，按 tier 映射寫入 config.yaml 註釋：

```
# tiers.strong.options.sampling   （thinking: true → Thinking Mode）
temperature: 1.0
top_p: 0.95
top_k: 20
min_p: 0.0
presence_penalty: 0.0
repetition_penalty: 1.0

# tiers.fast.options.sampling     （thinking: false → Instruct Mode）
temperature: 0.7
top_p: 0.80
top_k: 20
min_p: 0.0
presence_penalty: 1.5
repetition_penalty: 1.0
```

注意：thinking 模式卡片值 presence_penalty=0.0。若套用後段落複製仍復發，
升 presence_penalty 是第一調節旋鈕——但那是對卡片基準的刻意偏離，需實測驗證。

## 驗收標準（Verify）

- `uv run pytest tests/test_llm.py tests/test_config.py -q` 全綠；全套無回歸；ruff 通過。
- 行為驗收：
  - 全域 sampling 配置 → 請求頂層含 temperature/top_p、extra_body 含 top_k 等
    （單測斷言請求 payload）
  - tier options.sampling 覆蓋全域同名鍵
  - 未配置任何採樣 → 請求不含這些欄位（現有行為不變）
  - 非 openai-compatible 家族配擴展鍵 → 啟動報中文錯誤
  - chat_template 檔案存在 → extra_body 帶模板字串；檔案不存在 → 啟動報錯
