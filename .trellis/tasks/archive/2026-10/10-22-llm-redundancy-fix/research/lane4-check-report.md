# Lane 4（M3 術語批合併）trellis-check 報告 — inline 執行

> Deviation 紀錄：trellis-check sub-agent 一貫 model unavailable（host 層，4/5 次同錯誤）→
> 主 session 親審（2026-10-23）。模式與 Lane 1/2 一致。

## 檢查項判定

| # | 項目 | 判定 |
|---|---|---|
| 1 | design §4 對照 | ✓ 批宿主 `understanding.py:2255-2299`（`_reduce_terms_v2` 迴圈處）、`vote_merge_term_batch` analyzer.py:2021、config `bible.term_merge_batch_size: 20`（0=回退開關、ge=0 校驗） |
| 2 | AC#4 | ✓ 11 測試（全命中/單詞壞 JSON fallback 不連坐/整批回退/batch_size=0 等價/max_tokens 放大）；回歸 279 passed；整套 2006 passed / 3 pre-existing 失敗身份不變（實作者報 + 主 session 定向複核一致） |
| 3 | 併發契約 | ✓ 未動 Lane 1（base.py / _canonicalize_single_flight 全程原封，diff 交會區僅新增行）；批呼叫為 wave 主線程串行、無新併發鎖需求 |
| 4 | 穩定區前置 | ✓ `VOTE_MERGE_TERM_BATCH_USER = book_brief → term_blocks（每詞依序）→ index_map → FILL_RULE` |
| 5 | LLM 輸出保護 | ✓ `_TERM_BATCH_TOKENS_PER_ITEM=512 × N + 1024` 餘量、`llm.max_tokens` 帳面為上限；缺項丟回退≠長度型丟棄（語義閘）；`count assert` 超額項忽略為「未請求項」非批內丟失 |
| 6 | B2/R3 等價 | ✓ 實作者的「必要偏離」正當且必要：單詞重試成功時自 `term_fallbacks` 移除（否則誤寫 fail_streak/digest pop 破壞 digest-零-LLM 復用）——回歸測試證實（`test_poc_stable_rerun_zero_rich_votes` 等通過） |
| 7 | 文字系統 | ✓ 批模板用簡體與既有單詞路徑一致（歷史脈絡：該模板族為簡體主幹）；測試端字串對齊 |
| 8 | ruff / JSON 守衛清單 | ✓ 全綠；`tests/test_glossary.py:880` 批 system 已入 JSON 示例守衛清單 |

## 偏離紀錄（接受）

1. B2/R3 語意等價修正（上表 #6）——不偏離即破 `test_poc_*` 回歸，屬實作必要性非 scope蔓延。
2. 測試端繁簡字串對齊——模板文字系統一致性的衍生修。

## 遺留

- 批路徑的真 LLM 品質驗證待下輪 translate 實跑（M2 Go/No-Go 閘的候選證據）；安慰機制：`batch_size=0` 即時回退。
