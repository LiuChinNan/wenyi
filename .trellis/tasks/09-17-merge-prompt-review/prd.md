# merge prompts review katakana bug

## Goal

審查 merge/vote_merge prompts 鏈，找出為何 `アタシ`（片假名，莉々子）被歸一成 `あたし`（平假名，靜音），輸出可驗證 bug 清單與最小修復。只用 `state/..._All/*.json` 為最新實證。

## Background

- 實證：`analysis.json:3131-3161` 莉々子 deixis 計票 7x `アタシ` vs 1x `あたし`，`resolved` 卻為 `自稱「あたし」`；`472-484` merged 條目沿用 `あたし`，`target_voice` 寫 `我/老娘`。
- 普查：`research/vote-distinct-census.md` 顯示 `pragmatics.deixis` distinct率 1.00 / 全1票率 1.00，`pragmatics.target_voice/tenor/act` distinct率 0.98；`hair/breast/body` rich 自由句 distinct率約 0.68-0.71。
- 並發異常：`reading: よの`（截斷）、`ひいらぎさん`（含敬稱），違反 prompt 自身 reading 校驗條款。
- 鏈路：`trans_novel/agents/prompts.py:745-873`（MERGE/VOTE_MERGE_CHARACTER）+ `trans_novel/agents/analyzer.py:1183-1430`（`merge_character_bible`/`vote_merge_character`/`_resolve_votes`/`_count_votes`）。
- 方法：第一性原則 + 對抗審查；`geju` 開格局、`goudi` 收斂、`code-review` 審碼；一次只派一個 agent（串行）。

## Requirements

- R1 第一性：回到原文 surface 證據（`アタシ` vs `あたし` 章計數），不以空想 error 參與決策；每 bug 附 file:line 或實測輸出。
- R2 對抗審查：每個候選 bug 必須有反例檢驗（為何不是抽樣 tie-break 合法覆寫、不是 facet union 合法並存）。
- R3 範圍：默認只審 merge 鏈 prompts + 投票確定性代碼；glossary/nlp-fix 僅作污染旁證，不改。
- R4 證據標記：每個主張標 `[KNOWN]/[COMPUTED]/[INFERRED]/[COMMON]/[FRAME]/[GUESS]` + 信心 HIGH/MED/LOW。
- R5 不寫單元測試進 prompt 模板（調度硬約束）；確定性邏輯回歸測試可補。
- R6 不動 `state/..._All` 以外版本目錄（`.v*_bad`/`.good_v13` 僅作對照，不寫）。
- R7 實作範圍：P0 必做 `pragmatics.*` 子句級計票 + `deixis` schema/sub-key 層（`self`、對人關係鍵如 `someone1/someone2` 或可命名 relation）；P1 僅小拆 `hair/breast/body` 等 high-distinct rich detail，不做全 schema 重構。

## Acceptance Criteria

- [ ] bug 清單每條有：現象 + 實證錨點（`analysis.json:line` / `prompts.py:line` / `analyzer.py:line`）+ 觸發鏈 + 最小修復行級建議。
- [ ] 解釋 `resolved: あたし` 如何從 7:1 計票中產生（確定性 `_resolve_votes` 還是 LLM 自由裁決覆寫）。
- [ ] 解釋 `reading` 截斷/敬稱殘留為何未被條款 6/11 攔下。
- [ ] 修復建議分級：P0（改即止血）/ P1（防復發）/ P2（可選）。
- [ ] `pragmatics.deixis` 最小樣本可拆成 sub-key votes：`self=アタシ` 勝 `self=あたし`；對人稱呼（主角/靜音/波多江等）分 relation 投票，不再整串 8-way 平票。
- [ ] P1 `hair/breast/body` 小拆保留舊字串兼容；舊字串不丟資料，新結構供後續 facet-aware 合成。
- [ ] `ruff` + 相關 `pytest` 綠（若有碼改；純審查則列出應跑命令）。

## Out of Scope

- 不重跑全書管線、不重寫 `analysis.json` 全量數據（除非驗證用最小樣本）。
- 不為 prompt 模板新增專門單元測試檔。
- 不碰 `glossary.db` 寫入路徑與 translator/polisher 主鏈。

## Decisions

- D1：本次採 B「審查 + 直接修 `prompts.py`/`analyzer.py`」。
- D2：P0 聚焦 pragmatics：子句級計票 + deixis sub-key/relation schema；P1 只小拆 high-distinct rich detail（hair/breast/body），不做全量 character schema 重構。
