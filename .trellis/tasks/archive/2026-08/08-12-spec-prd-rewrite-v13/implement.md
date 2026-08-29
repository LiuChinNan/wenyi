# implement — high-entropy 重寫執行計畫

> Task: `08-12-spec-prd-rewrite-v13`。重寫標準見 `design.md`。

## 執行清單（依序）

### Phase 1：meta prd.md 升 v12（誤導源頭，最優先）
- [ ] 檔頭版本狀態：v9 → **v12 CURRENT / v9, v3 DEPRECATED**
- [ ] 核心模型：pos.json/ner.json 雙檔 → **corrections.json 單檔**；
      overlay 重建 sidecar → **overlay 消費端即時純函數**
- [ ] 補主上 v12 原話（價值排序 NLP(60)<LLM(80)<主上續修(100)、
      「why so many json」、data cleaning loop 參考）
- [ ] Oracle 裁定表更新（P1-1..P1-6、P2-7/8/9、BMESO 定案）
- [ ] T03 行更新：corrections.json + refined 綁 source_digest + NER from 必填
- [ ] 舊 v9 全文標 DEPRECATED 移 Appendix（或保留主體 + 標記）

### Phase 2：meta design.md + implement.md 升 v12
- [ ] design.md：三硬改表、corrections.json 契約、overlay 純函數簽名
      `apply_pos_ner_overlay(sidecar, corrections, threshold=...)`
- [ ] implement.md：Phase 1-5 對齊 v12（ledger.py → corrections API、
      cli.py 刪 overlay 寫回、review-nlp 只寫 corrections）

### Phase 3：T05 / T06 / T08 prd 升 v12（平行，無相互依賴）
- [ ] T05：pos.json/ner.json → corrections.json 單檔帶 kind；
      upsert identity `(kind, target, scope, occurrence)`；global/local 並存
- [ ] T06：overlay 重建 → 純函數消費端；補 BMESO + N-gram dict_tags 契約
      （key = 2 prefix + target 或 target + 2 suffix；value = S-TYPE/B/I/E/O；
      from 不需要；來源 scope=global + conf ≥ 門檻）
- [ ] T08：review-nlp 只寫 corrections、不碰 sidecar/chapters；
      refined 綁 source_digest；NER from 必填

### Phase 4：T09 同步 + T04 小改
- [ ] T09 prd：pos.json/ner.json → corrections.json；
      `apply_pos_ner_overlay(sidecar, corrections, threshold=...)` 新簽名
- [ ] T09 design：§2.3 簽名更新；註明 T03 已落地 threshold kwarg
- [ ] T04 prd L32：引用 meta 契約更新為 v12（sidecar 只讀 raw）

### Phase 5：其餘 spec 檢查
- [ ] directory-structure.md：無 pos.json/ner.json 殘留？
- [ ] error-handling / database / logging / quality / guides：掃 v9/v10 關鍵詞

### Phase 6：語言認知學 review（oracle 對抗性審查）
- [ ] 送 oracle 讀 git diff 重寫檔，依 design.md §3 評分（抽 meta prd /
      meta design / T06 三檔）
- [ ] 不通過 → 修 → 重審；通過 → 收尾

### Phase 7：回報
- [ ] 驗收命令（design.md §5）全過
- [ ] 回報主上（不 commit，等確認）

## 驗證

```bash
rg -n "pos\.json|ner\.json|overlay 覆寫|source-lexicon|prepare-nlp-set" 重寫檔案
rg -n "v12 CURRENT" 重寫檔案
rg -n "主上|Oracle|Deprecated" 重寫檔案
```

## 回滾

- 文件重寫無 code 風險；若方向錯，git checkout 單檔即回滾。
- 已 v12 基準檔（T03 四檔、意圖原典、flow-diagrams、glossary-guidelines）
  **不得改動**——重寫只觸及列於 prd.md 盤點表的檔案。
