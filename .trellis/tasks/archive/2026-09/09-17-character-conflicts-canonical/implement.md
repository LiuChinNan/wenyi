# Implement：character conflicts 回 canonical.json

## Checklist（順序執行）

1. [x] 改 `understanding.py:1515-1554`：conflict 操作對象改局部 `role_conflicts`，落點 `canonical["conflicts"]`；保留 R10 remap + F1 語義
2. [x] 遷移邏輯：`analysis` 有 `character_conflicts` → 去重併入 → `del` 鍵；`canonical` 遺留角色行同鍵去重（R1 保守保留判不出者）
3. [x] 寫入序：`save_canonical` 先、`save_analysis` 後（現 `:1589` 前插入 canonical save）
4. [x] 註解：重寫 `:1184` + `:1515` 落點描述
5. [x] 測試：改 `test_canonical_vote.py:682-683,1242-1254` 斷言到 canonical；新增：去重測試、刪鍵測試、跨文件重放收斂測試
6. [x] 全仓 grep `character_conflicts` 零殘留（代碼+測試+spec+docs）
7. [x] spec：`canonical-dealias.md` R3/§8 落點更新
8. [x] `ruff` + 全 `pytest` 綠

## Validation

```bash
uv run ruff check trans_novel tests
uv run pytest tests/test_canonical_vote.py -q
uv run pytest -q
```

## Rollback

- 單文件回滾：`git checkout -- trans_novel/pipeline/understanding.py`（變更集中一函數）
- 存量書籍未跑 finalize 前盤上零寫入；已遷移書籍回滾後下輪 finalize 按舊路徑重建 `analysis` 鍵（舊碼 `1517` 無鍵即跳過，`1554` 重建）——可逆
- 驗收門：任一紅即停，不進 Phase 3.4
