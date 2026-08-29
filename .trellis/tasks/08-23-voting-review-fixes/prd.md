# 投票機制架構審查與修復

## Goal
追蹤 2026-08-23 對 `feat-v0.4.1` 本地改動（MAJOR VOTING / glossary provenance / meta purge / events 中繼資料）的對抗性架構審查結論並落地修復。來源：orchestrator + @oracle 對 `git diff` + `state/*/canonical.json` + `08-22-chapter-style-vote-merge` PRD/DESIGN 的交叉核對。

## 任務地圖
- child `08-23-urgent-voting-patch`：5 項緊急確定性高風險補丁（去最長 tier / provenance / 空 dict 清 SSOT / purge 接線 / chmod）。
- child `08-23-rich-synthesis-redesign`：rich 描述字段改 LLM 結構化合成（獨立 redesign，不併入補丁）。

## 跨 child 驗收（整合審查）
- [ ] 全倉 `reason:"信息量最大"` 不再產生（真實書 `canonical.json` 重跑後無此 reason）。
- [ ] `store.resolve_term` / `set_term_field` 人工路徑寫 `provenance='human'`；人工確認過的 auto 條目不再被 purge 刪。
- [ ] `uv run pytest` + `uv run ruff check .` 全綠。
- [ ] 舊 state 重跑不靜默清空既有正確 SSOT（空 dict 回退保留已知值）。
- [ ] rich 字段合併產結構化記錄 + 固定 conflict schema；原始章 evidence 永不因少數刪除。

## 依賴
child1 與 child2 可並行規劃；child2 實作不依賴 child1，但兩者都改 `analyzer.py` 投票路徑，實作期需避免同區段衝突。建議 child1 先合入，child2 基於清理後 `_resolve_votes` 重做 rich 路徑。

## Out of Scope
- 不重建 style 投票（已用 LLM 聚類，本輪不動）。
- 不擴展固定子屬性 schema ontology（A 方案暫緩，待真實高頻字段證據）。
