# Design — high-entropy 重寫標準 + 語言認知學 review 準則

> Task: `08-12-spec-prd-rewrite-v13`。
>
> 本檔定義兩件事：
> 1. **high-entropy 重寫標準**——每份重寫文件的內容骨架（§2）
> 2. **語言認知學 review 準則**——重寫後如何驗證意圖未被低熵化（§3）
>
> 依據：主上 2026-08-12 原話（見 prd.md）+ 已 v12 基準檔的實務範例
> （`08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md` 是最佳示範：
> 完整保留主上原話、三次偏航軌跡、Oracle 對抗性論證、代價）。

---

## 1. 問題本質（為什麼過去會低熵化）

**症狀**：過去幾輪把主上決策 context 壓成「裁定表 / 一行契約 / 結論式
摘要」——例如 HANDOFF_0812_2351.md 的 oracle 裁定表、meta prd 的「三個
定案」一行句。讀者看到結論，但看不到：

- 主上**原話**（怎麼說的、語氣、強調了什麼）
- **為什麼**選這個方案（對抗了什麼備案、否決了什麼）
- **代價**（選別的會怎樣、被拒項為什麼 edge）
- **偏航軌跡**（哪一版做錯了、被誰推翻、教訓）

**後果**：未來 AI 讀文件 → 只執行結論 → 遇到結論沒覆蓋的情境 →
自己補腦 → 偏離主上意圖 → 主上再次暴怒。

**修復原則（一句話）**：文件是「意圖的載體」，不是「結論的索引」——
**寫出決策的完整推理鏈，讓未來 AI 可以重演主上的思考**。

---

## 2. high-entropy 重寫標準（每份重寫文件的內容骨架）

### 2.1 必須包含的 7 層（缺一不可）

| # | 層 | 內容 | 範例來源 |
|---|---|---|---|
| 1 | **版本狀態表頭** | 檔頭標 `vN CURRENT / 舊版 DEPRECATED` + 一句話現況 | T03 prd.md 表頭 |
| 2 | **主上原話引用** | 相關決策的主上原話（原句引用，非轉述）；長引文用 blockquote | 意圖原典 §0.3 六步規格 |
| 3 | **決策軌跡** | 選了什麼 / 否決了什麼 / 為什麼（含備案與代價）；版本演進表（v3→v9→v12）| 意圖原典 §1 版本軌跡 |
| 4 | **對抗性論證** | Oracle finding + 主上裁定 + 處理結果（表格或清單，每項註明接受/拒絕/降級）| HANDOFF_0812_2351 §2 |
| 5 | **契約細節** | v12 三硬改 + corrections.json 結構 + BMESO dict_tags + C1-C6 約束 | flow-diagrams 圖 2 |
| 6 | **代價與風險** | 每個設計選擇的代價、失敗模式、緩解 | 意圖原典 §6 |
| 7 | **警示（給未來 AI）** | 「不要做 X」「Y 是 v9 復辟」「先讀 code 再問」| HANDOFF_0812_2351 §10 |

### 2.2 語言風格規則

- **原話優先**：能引用主上原話就不要轉述；轉述時標明出處。
- **原因 > 結論**：每個契約條款寫「為什麼」；禁止只剩「是什麼」。
- **對抗性殘留**：被否決的方案要保留（標 DEPRECATED），寫清否決原因——
  這樣未來 AI 才不會重蹈覆轍。
- **台灣繁體中文**：文件語言台灣繁體（依主上要求），程式識別符英文。
- **證據錨點**：code 事實標 `file:line`；決策事實標來源
  （HANDOFF 檔名 / 意圖原典 §x / oracle 審查）。

### 2.3 舊版處理規則

- 舊版全文保留於 `## Appendix A（DEPRECATED）`，檔頭標
  `> Deprecated by v12（2026-08-12，主上定案 A）`。
- **不刪決策軌跡**（AGENTS.md 全域最小化修改原則 + 主上明令）。
- 新舊對照表（v9 vs v12 關鍵分歧）放主體，防誤讀。

---

## 3. 語言認知學 review 準則（意圖保留度驗證）

> 主上要求：「update diff 通過語言認知學的團隊成員 review，沒有把我在
> context 對話中的意圖，太過精減，變成 low entropy text。」

### 3.1 Review 者

- 由 **oracle**（對抗性審查）+ **orchestrator 自檢**（雙重驗證）執行。
- oracle 讀 `git diff` 中重寫的檔案，逐檔評分。

### 3.2 評分維度（每維 1-5 分，共 6 維，滿分 30）

| # | 維度 | 5 分標準 | 1 分標準（失敗）|
|---|---|---|---|
| E1 | 意圖完整性 | 主上原話/決策原由完整可讀，未轉述失真 | 只剩結論表，原話消失 |
| E2 | 決策軌跡 | 選/否決/代價完整呈現，含備案 | 只有「定案 X」，無 why |
| E3 | 對抗性論證 | Oracle finding + 裁定 + 處理逐項列 | 審查結果被吞掉 |
| E4 | 契約精確度 | v12 三硬改 + BMESO + 約束正確無殘留 | 仍有 pos.json/ner.json、overlay 覆寫 sidecar 殘留 |
| E5 | 歷史保留 | 舊版 appendix 完整 + DEPRECATED 標記 | 舊版被刪 / 無標記 |
| E6 | 未來導向 | 警示「勿重蹈」存在、閱讀者可重演決策 | 讀完仍不知「為什麼」|

### 3.3 判定規則

- 單維 ≤ 2 分 → **該檔不通過**，回重寫。
- 全部 ≥ 3 分 → 通過。
- 隨機抽 3 檔評分（meta prd / meta design / 任一 child prd），
  全部通過 = review 通過。

### 3.4 Review 檢查清單（oracle 逐檔對照）

- [ ] 檔頭版本狀態標記存在且正確（v12 CURRENT）
- [ ] 無 `pos.json` / `ner.json` 雙檔殘留（應為 corrections.json 單檔）
- [ ] 無「overlay 覆寫 sidecar」殘留（應為 sidecar 只讀 raw + overlay 純函數）
- [ ] 無「source-lexicon.tsv / prepare-nlp-set / freeze / HanLP dict 注入
      重標註」當成現行設計（應標 DEPRECATED）
- [ ] BMESO + N-gram dict_tags 契約在 T06 相關文件（提及）
- [ ] 主上原話引用存在（至少 1 處，非轉述）
- [ ] 決策軌跡含「否決了什麼 + 為什麼」
- [ ] Oracle finding 有處理結果（接受/拒絕/降級）
- [ ] 舊版 appendix 存在且標 DEPRECATED

---

## 4. 執行順序（依賴圖）

```
Phase 0（本設計定稿）→ task.py start
Phase 1：meta prd.md（誤導源頭，最優先）
Phase 2：meta design.md + implement.md
Phase 3：T05 / T06 / T08 prd（平行，無相互依賴）
Phase 4：T09 prd + design 同步、T04 小改
Phase 5：其餘 spec 檢查（directory-structure.md 等）
Phase 6：語言認知學 review（oracle 對抗性審查 diff）
Phase 7：回報主上（不 commit，等確認）
```

## 5. 驗收命令

```bash
# 殘留關鍵詞掃描（應零命中或僅出現在 DEPRECATED appendix）
rg -n "pos\.json|ner\.json|overlay 覆寫|source-lexicon|prepare-nlp-set|freeze" \
  .trellis/tasks/08-11-prepare-nlp-loop/{prd,design,implement}.md \
  .trellis/tasks/08-11-T0{5,6,8}-*/prd.md \
  .trellis/tasks/08-12-translator-nlp-consume/{prd,design}.md \
  .trellis/tasks/08-10-T04-nlp-sentence-split/prd.md

# 版本標記檢查
rg -n "v12 CURRENT|CURRENT" 上述檔案

# 語料關鍵詞（每檔至少 1 處）
rg -n "主上|原話|Oracle|Deprecated" 上述檔案
```
