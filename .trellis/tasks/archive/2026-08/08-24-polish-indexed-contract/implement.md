# 執行計畫：潤色帶索引輸出契約

## 順序清單

1. **polisher.py 校驗重寫**（`_rewrite_once`）
   - [ ] 新增索引對象解析：dict 檢查、`i` 整數、`text` 字符串/非空白
   - [ ] 索引集合恰為 `{0..n-1}`（缺/重 → `polished_mismatch` + detail）
   - [ ] 按 `i` 排序返回 `text` 列表
   - [ ] `_log_structural_error` 照舊落盤（got 改存原始 items 對象）

2. **polisher.py 恢復路徑重寫**（`_adaptive`）
   - [ ] 刪除拆半遞歸分支與 `polish_chunk_split` 事件
   - [ ] 糾偏重投遞歸傳 `depth+1`；`depth >= MAX_RECOVERY_ROUNDS` 或單段 → 硬拋
   - [ ] 更新模塊 docstring 與函數 docstring（只陳述已觀測模式，勿泛化）

3. **_corrective_note**：新形狀示例 + detail 回灌 + 「索引恰為 0..n-1」明示

4. **prompts.py 六處模板**：JSON 形狀改索引對象表述
   （POLISHER_SYSTEM:338 / USER:353 / EXPAND_SYSTEM:376 / EXPAND_USER:391 /
   DRILL_SYSTEM:404 / DRILL_USER:419，行號以當前文件為準）

5. **tests/test_polisher_modes.py**
   - [ ] `_ok_response` 助手改產生索引對象格式（或新增 `_idx_response`）
   - [ ] 既有用例遷移到新契約
   - [ ] 新增：亂序自動重排（0 次額外呼叫）、缺索引、重複索引、
         `i` 非整數、缺 `text`、空白 text 重投 2 輪上限（斷言呼叫次數 = 3）、
         單段批失敗硬拋、全流程無 `polish_chunk_split`

6. **spec 同步**（Phase 3.3 一併）：`.trellis/spec/backend/error-handling.md`
   修訂恢復分級描述（拆半已刪、糾偏 2 輪生效）

## 驗證命令

```bash
uv run pytest tests/test_polisher_modes.py -q     # 目標：全綠
uv run pytest -q                                  # 全套無回歸
uv run ruff check trans_novel/ tests/
grep -rn "polish_chunk_split" trans_novel/ tests/ # 目標：0 命中
```

## 審查門與回滾點

- 步驟 1–3 完成後自查一次契約語義再動測試（步驟 5）。
- 單一邏輯變更單元；如需回滾，整體 revert 即可，state/ 不受影響。
