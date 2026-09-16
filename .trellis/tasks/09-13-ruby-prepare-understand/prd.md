# PRD — prepare/understand ruby 注音抽取與語義陷阱感知

> **LEGACY**：v1 規劃快照存於 `research/planning-v1-legacy.md`。
> **Deprecated by** 2026-09-13 revalidation（`research/ruby-revalidation.md`）。

## Why（現況 / 真正價值 / 證據）

- **現況**：EPUB ingest 把 `<ruby>` 的 base 寫進正文、`<rt>` 讀音寫成 `〘reading〙` 內聯進 `Segment.source`；`eff = source_annotated or source`，inline reading 已進 LLM prompt。reading 本身未全面遺失；**真正遺失的是 DOM 指定的 base↔reading 配對與 occurrence 身分**——bearing 字串不含 base 起點（實測 `A<ruby>梅<rt>うめ</rt></ruby>` 與 `<ruby>A梅<rt>うめ</rt></ruby>` 都輸出 `A梅〘うめ〙`，base 起點不可逆，`ruby-revalidation.md` §2 probe `dom_collision`）。
- **真正價值**：讓原文 DOM 指定的 base↔reading 配對可獨立檢視、可定位到書/章/原段落/第幾次出現，並據此產生 glossary reading/note 建議與 understand 的語義歧義標記。
- **證據（兩個不同案例，不混淆因果）**：
  - **構造 partial 樣本**：`梅〘うめ〙屋敷櫻子〘こ〙` 的 marker 串接只得 `うめこ`（部分注音，缺 `屋敷櫻` 中間字讀音）。
  - **真實全注音 vs DB 不完整**：ch11 的完整 ruby 串可讀為 `うめやしきさくらこ`，但 DB 中 `梅屋敷櫻子` 的 reading 為 `うめやしき`（`ruby-revalidation.md` §5 唯讀 DB：1090 rows / 1065 非空）。
  - 兩者是**不同樣本**：前者是構造字串的 partial 標音，後者是真實全注音與 DB 既有值的差異；不可把「二者不相等」當錯誤判準。

## 需求（R1–R4）

### R1 — DOM 配對可檢視
- **需求**：可獨立檢視原文 DOM 指定的 base↔reading 配對。
- **可觀測驗收**：
  - 兩個不同 DOM 同 bearing（`A梅〘うめ〙`）能區分 base 起點。
  - 普通 ruby、多 `<rt>`、部分標音皆保留（多 rt 由 P0 fixture 決定是否支援 nested，明示結果）。
  - **不在此固定 metadata schema 欄位**（shape 候選見 design，未凍結）。

### R2 — occurrence 可定位
- **需求**：每個 base↔reading 配對可定位到「書 / 章 / 原段落 / 第幾次出現」。
- **可觀測驗收**：
  - 重複 surface 的第二例可獨立取值（`梅〘うめ〙と梅〘ばい〙` → 第二例 reading 為 `ばい`）。
  - split 後仍指回原 base；`source`/`template` 保持 byte-identical。
  - 不需 NLP sidecar（`nlp.refine` 可借 offset 概念但非 DOM parser）。

### R3 — understand 具名可檢索語義欄位
- **需求**：`ruby_sense_divergence` 具名、可檢索，且能回溯其 occurrence 與理由；不用 note 前綴替代 machine 欄位。
- **可觀測驗收**：
  - 構造輸出可持久保存 / 讀回 / 檢索（fake 只驗管道，不等於語義通過）。
  - 固定帶 label 的正/負例做 LLM 評估，記錄原始輸出與人工判定；模型預算/呼叫待批准，不聲稱已通過。
  - **不在此指定欄位型別（string/bool）或 global fields**；occurrence→analysis projection 待 P0/P2 研究後定案。

### R4 — glossary 讀音提案與既有 confirm/write 權威
- **需求**：以原文 ruby 證據產生 glossary `reading`/`note` 建議，沿用已確認的寫入權威（`Refiner.research/apply`；`glossary refine` 確認/`--yes`；`glossary-refine` dry-run/`--apply`）。
- **可觀測驗收（三類樣本，描述正面結果）**：
  - **完整**：完整 ruby 串可提案回填 `reading`。
  - **部分**：部分標音不假冒完整讀音（只標記為 partial，不補全）。
  - **既有非空但不完整**：DB 既有 reading 與原文完整串有差異時，可展示差異待確認。
  - 拒絕 / 未 apply 時 DB 不變；explicit apply 用既有 policy，未評估的 policy 不改。

## 範圍（含既有需求全貌與新增使用者 reuse 意圖）

- **既有需求**：prepare 抽取 ruby reading 為獨立欄位；understand 感知表記/讀音義歧義；glossary 回填 reading 與歧義標記。
- **新增 reuse 意圖**：優先重用既有 `Refiner.research(source, existing_entry_context)` / `RefineSuggestion(reading, note, rationale)` / `prompts.render` 以及既有 analyzer fields/vote for entry identity。DOM readings 是證據，不是第二 glossary SSOT。
- **不做（區分兩階段，避免與 R4 矛盾）**：
  - **本次 brainstorm / P0 proof 階段**：不寫 `state/`、不寫真 DB（唯讀查樣本即可）。
  - **未來產品 prepare 階段**：必要時寫 chapter JSON（`Segment.meta` 候選欄位）；glossary 經使用者確認後正常 DB 寫入允許（R4）。
  - 不自動舊書 migration。
  - 不改 `source`/`template` 儲存格式（ruby 仍由 template DOM 保留）。
  - 不改翻譯結果。
  - 不新增獨立 DB / LLM / vote / 專門 prompt 單元測試檔。
  - 舊書要證據先原 EPUB dry-run 到臨時 report 且比對 source/anchor，不能 `prepare --force`。

## 未解技術題（最多兩項，待 P0 驗證）

1. **base-only / marker span 的最小 shape**：`meta.epub_ruby` 是否只需 base-only（不記 marker 範圍）？多 `<rt>` 與 nested 是否支援，由 P0 fixture 決定並明示結果。
2. **occurrence 語義 projection**：`ruby_sense_divergence` 的 occurrence→analysis projection 尚未證明；既有 `_clean_field(bool)` 清空僅反證原設計，**不能推導唯一正解是 string bool**；projection 待 P0/P2 研究後定案。

> 舊 seed（兩 caller 全書層）問題已裁決，不再當第三項 blocker。

## 規劃狀態

- 本 PRD 為**規劃中**，未 ready；待 P0 驗證 gate 通過 + artifact review + 使用者批准後，才 `task.py start` 進入實作。
- 語義效果無 LLM 實證；構造 `友/てき` vs `友/とも` 作人指定分歧/普通對照，非真書/非模型能力證據。
- 未來真實 LLM 評估用固定樣本 + 可觀測輸出/人工判定，預算/呼叫待批准，不能因此把需求移出 acceptance。
