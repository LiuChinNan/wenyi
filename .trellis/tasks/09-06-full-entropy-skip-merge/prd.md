# 滿熵免回寫 merge 閘

## Goal

bible 滿熵條目凍結免重 merge（0 請求），保檢出數，省 strong-tier 調用，防「不明」覆寫已知。

## Requirements

- 跳閘（全滿足才跳過該角色 `vote_merge`）：
  1. 身份欄（target/reading/gender）全解無 conflict；
  2. rich 全非空非未知 + pragmatics 7 欄有值；
  3. 本章該 source 證據零新增葉值（逐葉比對既有 entry）+ 無新 alias。
- 永不跳：新 alias / identity 衝突 / manual（provenance=human）/ conflict 未解。
- 檢出端不動：analyzer 逐章數照出；閘只管 merge-back。
- 事件留痕：跳過記 `bible_merge_skipped{source, reason=entropy_full}`（遙測可審）。

## Acceptance Criteria

- [ ] 滿熵重跑該角色 0 LLM 請求；有新 alias/衝突仍重 merge。
- [ ] 早凍錯可復：manual 改 target 後下一輪必重 merge。
- [ ] ruff + `pytest tests/test_canonical_vote.py tests/test_chapter_bible_reconcile.py` 綠。

## Decisions

- 滿熵定義 = A（2026-09-06 主上定案）：身份欄全解 + rich 全非未知 + pragmatics 7 欄有值 + 無 conflict + 本章零新增葉值，全滿足才跳過。

- 渲染蒸餾（siblings）；滿熵定義變更（見 parent Q-B 待決，定義落定後本 prd 跟改）。

## Dependencies

- 依賴 parent Q-B（滿熵可執行定義）落定後才可 `task.py start`；執行序排三 sibling 之後（Staged 後半）。
