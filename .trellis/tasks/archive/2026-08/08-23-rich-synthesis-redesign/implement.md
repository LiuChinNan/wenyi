# 實作計劃 — rich 結構化合成

## 順序（依賴 child1 先合入）
1. child1 合入後，確認 `_resolve_votes` 已無最長 tier。
2. `prompts.py`：rich 字段合成 prompt 改要求結構化輸出（sub_attrs + conflicts + evidence_refs）；加「章證據非獨立觀測 / 矛盾記 conflict 不刪」指引。
3. `analyzer.py`：新增 rich 合成解析（schema 白名單 / 不明=absence / 畸形回退 base）；`vote_merge_character`/`vote_merge_term` 的 rich 字段改走合成，不再 `_resolve_votes`。
4. 舊 state 相容讀取（缺子屬性回退原字串）。
5. digest 輸入更新；舊 analysis 容忍。
6. 測試：單元 + 真實書集成。

## 驗收閘
- `uv run pytest` 全綠；真實書 `canonical.json` 重跑無 `信息量最大`。

## 回滾
- 獨立 commit；異常 revert。
