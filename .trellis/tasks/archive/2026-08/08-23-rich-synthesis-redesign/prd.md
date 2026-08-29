# rich 字段結構化合成 redesign

## Goal
將 character/term 的 rich 描述字段（open-text，如 `breast detail` / `note` / `sexual_*` / `human` 描述）從「host 對整條不透明字串計票」改為「既存 strong LLM 結構化合成；host 只驗 schema / provenance / conflict」。解決 exact-match 必然平票 + 最長 heuristic 偽造確定性。

## 需求
1. rich 字段歸併改為 LLM 合成：輸入=逐章該字段全部變體 + sampling；輸出=結構化合併記錄（子屬性分維度，如 size/color/areola/nipple）+ 固定 `conflicts[]` + `evidence_refs[chapter]`。
2. host 職責收斂：schema 白名單 / identity(source/canonical) 綁定不可變 / `不明`·空=absence 讓位有值 / 畸形 dict 回退既有已知值不清空 / conflict 固定形狀。
3. 矛盾處理：真矛盾（C杯 vs F杯、男胸 outlier）記 conflict 留 evidence_refs，**不靜默刪**；`不明` 類視為未觀察非矛盾。
4. 「章證據非獨立觀測」契約：同 cheap prompt、相鄰章重複描述產生假多數；合成不得用靜態多數直接刪除少數；性別/身體/時間演變字段禁用靜態多數刪除。寫入 design + prompt。
5. 輸出結構化，非自由文本；舊 state 遷移：既有 `breast detail` 字串槽位相容讀取（缺子屬性時回退原字串）。

## 驗收標準
- [ ] rich 字段合併產結構化記錄（含子屬性 + conflicts + evidence_refs）；host 不再對 rich 字段做 `len()`/exact-match 計票。
- [ ] 真實書 `state/.../canonical.json` 重跑：rich 字段無 `reason:"信息量最大"`，矛盾處有 conflict 條目與章來源。
- [ ] `不明`/空值不計入多數分母、讓位有值。
- [ ] 原始章 evidence 在 state 中保留（不因少數刪除）。
- [ ] digest 輸入含新結構；舊 analysis 缺子屬性容忍。
- [ ] `uv run pytest` + `uv run ruff check .` 全綠；新增 rich-synthesis 單元 + 集成測試。

## 約束
- 不擴展固定子屬性 ontology（A 方案暫緩）。
- 不動 style 投票（已 LLM 聚類）。
- 與 child1 協調：child1 先刪最長 tier；本任務基於清理後 `_resolve_votes` 重做 rich 路徑。
