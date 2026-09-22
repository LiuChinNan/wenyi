# Grid row stability + needs-review default filter + CSV grep counts

## Goal

Grid 行穩定（點選不再跳位、瀏覽不再被重排拖慢）；命中數改吃 `glossary_candidates.csv`
單一批量源，禁前端逐詞 grep；默認只看待審（ok + 未確認 + 非 retired）。

## Requirements

1. 行穩定：數據到達（count/refresh）不得重排用戶正在看的列表；選中行 pinned；
   排序只在用戶改排序/篩選時重算。已確認行不得因 count 先到而插到未確認行前。
2. Count 來源：`glossary_candidates.csv` 第 14 欄 `grep_count`（SSOT；export 已按它倒序，
   `glossary/export.py:403`；實例 `580`）。前端禁止逐詞 grep fan-out（刪 `useGrepCounts`
   漸進解析）；後端一次給全量（讀 CSV 單批，零 grep）。無 CSV → count 列 gray out +
   tooltip `trans-novel glossary export <input>`。
3. 默認過濾：`status=ok` + `keep=0`（未確認）；retired 本就被 `ok` 排除；新增
   confirmed（`keep=1`）/ unconfirmed 維度供切換，不再 confirmed 混排。
4. 过程：geju/goudi 開格局收斂 + code-review 審查 + 波多江 2239 命中實例驗證。

## Non-goals

- 後端排序；虛擬化；occurrence target（另案）；retire 按鈕（另案）。
- 改 CSV 格式或 export 語義。

## Acceptance Criteria

- [x] 連點首個未確認行 10 次，行序零跳動；選中行不受 count 到達影響。
- [x] 無逐詞 grep 請求（network：count 只一批）；無 CSV 時 gray + tooltip 正確。
- [x] 默認列表 = ok + keep=0；retired 不出現；confirmed 可一切換回。
- [x] `vitest` + `tsc --noEmit` 全綠。

## Notes

- 病根：`{field: grep_count, desc}` + 6 路漸進 count → 每次到達重排（上一 task 設計債）。
- CSV 實證：`state/全人類…_All/glossary_candidates.csv`，`grep_count` 欄位存在。
