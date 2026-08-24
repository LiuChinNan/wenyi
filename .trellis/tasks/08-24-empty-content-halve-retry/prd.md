# PRD：空響應偵測（empty_content）+ 砍半重試一次

## 為什麼做（Why）

實測案例（`state/…_All/polish_errors.jsonl` 記錄 1–3，events.jsonl 21:49–21:51）：
Qwen3.5-27B（thinking: true）把整個輸出預算燒在 reasoning（7664–14772 字元），
正文 `content_len=0`、`finish_reason="stop"`。空字串過不了截斷守衛
（僅攔 `finish_reason=="length"`），下游 `parse_json_loose("")` 失敗誤報
`malformed_json`；糾偏重投 2 輪全部同樣空響應，浪費 ~2.8 萬 token 後 abort。

失效類已被 config.yaml:16-20 註釋記載（「thinking 燒光預算不吐答案」），
但當時只在 fast tier 關 thinking 規避，strong tier 無防護。

## 要改什麼（What）

1. **provider 層偵測**（`llm/providers/_openai_compatible.py`，緊隨現有
   finish_reason=="length" 攔截之後）：`content == "" && finish_reason == "stop"
   && len(reasoning) > 0` → 拋新異常 `EmptyContentError`（消息含 reasoning 長度、
   completion_tokens 與建議），不再讓空串流入下游。
2. **agent 層砍半重試一次**（`agents/polisher.py:_adaptive`）：捕獲
   `EmptyContentError` → 批 >1 段且未砍過 → 對半拆兩份各自重投**一次**；
   單段或砍半後仍空 → 上拋。不做盲目原輸入重試（實證：同一批連續 3 次空響應）。
3. 錯誤可觀測：Polisher 捕獲時以 `reason="empty_content"` 寫
   polish_structural_error 事件與 polish_errors.jsonl。

## 不做什麼（Not）

- 不做 tenacity 盲目重試——每次重投都是萬級 token 成本，實證原輸入重試無效。
- 不動 Gemini provider（無實證案例；openai-compatible 家族為實際使用方）。
- 不動 translator/reviewer 的恢復邏輯（它們會收到更誠實的錯誤消息即可）。
- 不加「關閉 strong tier thinking」等配置變更（行為開關由主上自決）。
- 不猜測 vLLM reasoning-parser 版本問題（未驗證，服務器側另行核查）。

## 驗收標準（Verify）

- `uv run pytest -q` 全綠無回歸；`uv run ruff check` 任務範圍內通過。
- 行為驗收：
  - 空 content + stop + reasoning>0 → `EmptyContentError`（reason="empty_content"），
    SDK 恰呼叫 1 次（不被 tenacity 重試）。
  - 非 content 空 / reasoning 為空的組合 → 行為不變。
  - Polisher 收到 EmptyContentError：17 段批 → 拆成兩半各重投一次（呼叫數可斷言）；
    兩半成功則整批成功。
  - 單段批 EmptyContentError → 直接上拋；砍半後仍空 → 上拋，總呼叫數有上限。
  - CLI 邊界顯示中文消息含「empty_content」與 reasoning 長度建議。
