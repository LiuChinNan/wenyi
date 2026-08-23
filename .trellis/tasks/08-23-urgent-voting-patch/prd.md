# 5 項緊急確定性補丁

## Goal
修復審查發現的 5 項確定性高風險缺陷（非 redesign，局部最小修復），恢復資料正確性與契約一致性。

## 需求（5 項，各自獨立可驗收）
1. **刪最長 tier**（`analyzer.py:273-277`）：`_resolve_votes` 移除 `max(winners, key=len)` 的「信息量最大」分支；平票且 sampling 缺值時改 `unresolved.append(leaf_key)`，交既存 strong LLM 裁決。僅保留 identity 離散字段的 host plurality + 合法 sampling 裁決。
2. **修 provenance 合約**（`store.py:519 resolve_term` / `:528 set_term_field`）：人工路徑 `UPDATE ... SET provenance='human'`；確保人工確認過的 auto 條目標 `human`，不再被 purge 刪。
3. **空 dict 清 SSOT**（`analyzer.py:702-736` 及 term/style 合併）：`_ask_json(default=None)` 把 `{}` 視為成功→靜默清空。改為 `{}` 視同失敗，走與異常同回退；6 鍵 / term 欄位用 `_prefer_known(base, model)`，不為空。
4. **purge 接線 / 死功能**（`orchestrator.py:2052 purge_meta_evidence`）：全倉無生產呼叫點。在明確使用者確認流程中接線；未確認不得自動刪。否則從 PRD/DESIGN 刪「已實現 purge」表述。同時修 `_narrative_source_corpus`（`:1965`）謂詞：先收全部非-meta 源文，chapter_analysis 只補術語證據。
5. **chmod 破壞性**（`opencode_resume_key.sh:2`）：刪 `chmod 0 /usr/local/bin` 兩行，避免中途失敗遺留不可執行目錄。

## 驗收標準
- [ ] `tests/test_canonical_vote.py:159` 改為 assert `reasons["target"]` 為 `自由裁决`/`unresolved`（不再 `信息量最大`）；`pytest` 全綠。
- [ ] `store` 單元：人工 `resolve_term`/`set_term_field` 後 `all_terms()` 該條 `provenance=='human'`；先前 auto 條目經人工 resolve 後不被 purge 第 4 層刪。
- [ ] 空 dict LLM 回傳：merged 保留 base 已知值，不寫空串/None 覆寫。
- [ ] purge 有生產呼叫點或 PRD/DESIGN 已聲明未落地；`_narrative_source_corpus` 含未分析敘事章源文。
- [ ] `opencode_resume_key.sh` 無 `chmod 0`。
- [ ] `uv run pytest` + `uv run ruff check .` 全綠。

## 約束
- 最小修改原則：只修這 5 項，不順手重構、不改 rich 字段合併契約（歸 child2）。
- 不違反 LLM 輸出保護：回退保留已知值，非截斷模型結果。
