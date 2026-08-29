# Translator LLM 呼叫路徑查證（R4，2026-08-28）

## 結論

翻譯階段（G1 生成）**已經落 strong**，無須改 code。

## 查證過程

PRD 背景假設「`translator.py` 無 tier/`_ask_json` 呼叫（直呼 client）」，實查後
發現該假設已過時——實際 translator 早已經 `_ask_json(..., tier="strong", ...)`：

- `trans_novel/agents/translator.py`：僅為 re-export 相容包，本身無 LLM 呼叫。
  ```python
  from ..assemble.translator import AlignmentError, Translator
  ```
- 真實翻譯實作在 `trans_novel/assemble/translator.py`：
  ```python
  # assemble/translator.py:66（_call_batch）
  items = self._ask_json(system, user, tier="strong", key="translations")
  ```
- `pipeline/orchestrator.py:51` 經 `agents.translator` 匯入同一 `Translator`。

## 影響

- `tier="strong"` → 吃 `llm.tiers.strong.options.sampling`（本任務已解開註解 =
  Qwen3.5 Thinking Mode 模型卡基準：temp 1.0 / top_p 0.95 / top_k 20 / min_p 0.0 /
  presence_penalty 0.0 / repetition_penalty 1.0）。G1 生成語意正確落地。
- 無「直呼 client 未帶 sampling」的漏洞；`_ask_json` 會依 tier 注入對應 sampling。
- 故 R4 結論 = **translator 免改**，僅記錄查證結果。若未來有人把 translator 改成
  直呼 `client.complete` 而漏帶 tier，才需補顯式 `tier="strong"`。
