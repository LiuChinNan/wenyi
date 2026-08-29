# 01 — Polisher 三 mode（expand/drill，等長契約）

**What to build:** `Polisher` 新增 `expand` / `drill` 方法，與既有 `polish()` 同一等長 JSON 契約（段數不變）；expand 沿目標參數方向加概念、段內 `\n` 分段；drill 剃刀收緊、不刪段。LLM 結構化輸出錯誤 → `PolisherError(ValueError)` + snake_case code 上拋（不靜默原樣返回）。prompts.py 新增對應模板。

**Blocked by:** None — can start immediately

**Status:** ready-for-agent

- [ ] tests 先紅後綠（fake_llm 驅動）：expand 等長 + `\n` 分段、drill 等長、錯誤上拋
- [ ] `pytest tests/ -k polisher` 綠；既有 `test_review_polish.py` 不破