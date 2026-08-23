# 實作計劃 — 5 項緊急確定性補丁

## 順序
1. `analyzer.py:273-277` 刪最長 tier；step3 改 `unresolved.append`，更新 docstring 與 `reasons` 允許值（去「信息量最大」）。
2. `tests/test_canonical_vote.py` 改 159 行及相關 assert（T4/Ticket 等引用「信息量最大」處）；同步 `test_canonical_vote.py` 其他最長假設。
3. `store.py` 加 `provenance='human'` 到 `resolve_term`/`set_term_field` UPDATE；補單元測試。
4. `analyzer.py` 空 dict 回退：改 `_ask_json` 失敗判定或 merge 層 `_prefer_known`；term/style 同處理。
5. `orchestrator.py` purge 接線或 PRD/DESIGN 聲明；修 `_narrative_source_corpus`。
6. `opencode_resume_key.sh` 刪 chmod 行。

## 驗收閘
- 每項改完跑 `uv run pytest -k <相關>`。
- 全綠後 `uv run ruff check .`。

## 回滾
- 每項獨立 commit；任項異常 `git revert` 該 commit。
