# 技術設計：空響應偵測 + 砍半重試一次

## 分層職責

```
_openai_compatible.py   偵測 content=="" && stop && reasoning>0 → EmptyContentError
        ↓ （不 tenacity 重試；原輸入重試已證無效且昂貴）
llm/errors.py           EmptyContentError(ValueError)，reason="empty_content"
        ↓ （沿現有異常路徑上拋，CLI 邊界 ValueError 捕獲顯示中文）
agents/polisher.py      捕獲 → 落盤 empty_content 事件 → 批>1 且未砍過 → 對半各重投一次
```

## 1. `llm/errors.py`：新異常

```python
class EmptyContentError(ValueError):
    """thinking 模型燒盡輸出預算、正文為空（finish_reason=stop 但 content=""）。"""
    def __init__(self, *, stage, tier, reasoning_len, completion_tokens): ...
    # message: 中文 + reasoning_len/completion_tokens + 建議（減小批次/降低 reasoning_effort）
    self.reason = "empty_content"
```

對稱 `OutputTruncationError` 的構造與文檔風格。

## 2. `_openai_compatible.py` 偵測點

位置：現有 `finish_reason == "length"` 攔截（~:268）之後、`return content`（~:282）之前：

```python
if finish_reason == "stop" and not content and len(reasoning) > 0:
    raise EmptyContentError(stage=stage, tier=tier,
                            reasoning_len=len(reasoning),
                            completion_tokens=usage.completion_tokens)
```

- 不觸發 tenacity 重試：`EmptyContentError` 非 `httpx`/網路類異常，
  retrying.py 的選擇性重試自然放行直拋（實證原輸入重試 3 連敗）。
- `content=="" && reasoning==0` 的組合**不攔**（無實攔**（無實證案例，維持現狀）。

## 3. `polisher.py:_adaptive` 砍半一次

新增參數 `empty_splits: int = 0`，捕獲分支放在 PolisherError 分支**之前**：

```python
except EmptyContentError as error:
    self._log_structural_error("empty_content", len(targets), raw="",
                               system=system, user=user)   # 落盤供排查
    if len(targets) <= 1 or empty_splits >= 1:
        raise
    mid = len(targets) // 2
    left  = self._adaptive(..., targets[:mid], ..., empty_splits=empty_splits + 1)
    right = self._adaptive(..., targets[mid:],  ..., empty_splits=empty_splits + 1)
    return left + right
```

- `_rewrite_once` 內部不需感知：`client.complete` 直接拋 EmptyContentError，
  不會走到 parse/校驗。
- 成本上限：單子批最多 初投1 + 砍半後2 = 3 次呼叫；比誤報 malformed_json 後
  糾偏 2 輪（3 次全批呼叫、每次萬級 token）更省且更可能成功。
- 半批再遇 empty_content → 直接上拋（「只砍半重試一次」語義）。

## 4. 觀測

- `_log_structural_error("empty_content", ...)` → events.jsonl 的
  polish_structural_error 事件 + polish_errors.jsonl 完整記錄（raw 為空串屬預期）。
- CLI 消息：EmptyContentError 繼承 ValueError，現有邊界捕獲即顯示中文，無需改 cli.py。

## 取捨

- **砍半 vs 盲試**：實證同一批 3 連空，盲試浪費；砍半縮短思考長度是唯一有依據的干預。
- **只動 openai-compatible 家族**：實際使用方；Gemini 無案例（YAGNI）。
- **回滾**：偵測點單處、agent 恢復分支獨立，revert 互不牽連。
