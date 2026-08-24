# 執行計畫：空響應偵測 + 砍半重試一次

## 順序清單

1. **`llm/errors.py`**
   - [ ] 新增 `EmptyContentError(ValueError)`：kwargs `stage/tier/reasoning_len/completion_tokens`，
         `reason="empty_content"`，中文消息含數據與建議（對稱 OutputTruncationError）

2. **`llm/providers/_openai_compatible.py`**
   - [ ] finish_reason=="length" 攔截之後加偵測：`stop && content=="" && reasoning>0`
         → 拋 EmptyContentError（usage.completion_tokens 取法參照同函數既有代碼）
   - [ ] 確認 tenacity 不重試該異常（跑 provider 測試斷言 SDK 呼叫 1 次）

3. **`agents/polisher.py`**
   - [ ] import EmptyContentError；`_adaptive` 加 `empty_splits: int = 0` 參數
   - [ ] PolisherError 分支之前捕獲 EmptyContentError：落盤
         `_log_structural_error("empty_content", ...)`；批≤1 或 empty_splits≥1 → 上拋；
         否則對半遞歸（empty_splits+1）
   - [ ] docstring 更新（只陳述實測模式）

4. **測試**
   - [ ] `tests/test_llm.py`（或 provider 對應測試檔）：空 content+stop+reasoning>0 →
         EmptyContentError、SDK 呼叫 1 次；content 空+reasoning 空 → 行為不變；
         正常路徑不受影響
   - [ ] `tests/test_polisher_modes.py`：
         - 全批 EmptyContentError → 拆兩半成功（斷言呼叫次數與結果順序）
         - 半批仍空 → 上拋（斷言總呼叫上限 = 3）
         - 單段批 → 直接上拋（1 次呼叫）
         - polish_errors.jsonl 落盤 reason=="empty_content"

5. **spec 同步**（Phase 3.3）：`.trellis/spec/backend/error-handling.md` 增補
   `empty_content` 錯誤碼、偵測條件與砍半語義；config.yaml 註釋若提及舊行為可一併修訂

## 驗證命令

```bash
uv run pytest tests/test_llm.py tests/test_polisher_modes.py -q   # 目標全綠
uv run pytest -q                                                  # 全套無回歸
uv run ruff check trans_novel/llm/ trans_novel/agents/polisher.py tests/
```

## 審查門與回滾點

- 步驟 1–2（provider 層）先行自驗，再動 polisher（步驟 3）。
- 兩層各自獨立可 revert；state/ 不受影響。
