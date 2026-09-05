# Merge pre-translation scan requests to 1-3 per chapter

## Goal

把每章翻譯前預掃 LLM 請求從現狀壓到邏輯 1–2 個（硬上限 3 個，物理批切不計），消除同一章全文在 user prompt 中被重複發送多次的浪費，同時不丟失現有產出契約（梗概 / 角色聖經證據 / 術語證據 / 風格鍵 / 對話預填）。

## Background（已驗證事實）

- 日誌樣本（`state/..._All/llm_request_logs.jsonl`，449 req / 449 resp）：`DialogAttributor 187 / Analyzer 162 / GlossaryExtractor 47 / Translator 30 / Synopsizer 18 / AnnotationAligner 5`；tier `cheap 788 / strong 52 / fast 36`。
- 同章全文重送實證：`Synopsizer.digest_chapter`（`synopsis.py:22`，`source[:8000]`，fast，max_tokens 600）與 `Analyzer.analyze_chapter[_once]`（`analyzer.py:714/771`，`source[:8000]`+book_brief+known_context，cheap JSON）各送一次同一窗口；`_map_chapter_evidence`（`understanding.py:340-439`）把兩者放同一 wave 線程池並行。
- 對話預填（`understanding.py:476`→`dialog_attribution.py:144`）不送全文：只送候選對話段分批（`max_chars_per_batch`+40段雙預算，`dialog_attribution.py:179`），但批數放大請求數。
- `GlossaryExtractor.extract`（`extractor.py:132`）需 `source+target` 對照，屬翻譯中/後，非純預掃。
- 現有冪等/續跑契約：`action_fingerprint`（`understanding.py:82`，MD5 input+rendered prompt+profile）、狀態機 valid/suspect_empty/empty_confirmed/failed、digest-only 快捷、`book_brief/known_context` 置空不觸 cascade 失效（`_fingerprint_messages:129`）。
- 前綴緩存設計：analyzer/synopsizer system 恆加 `INLINE_ANNOTATION_RULE` 使 vLLM 前綴命中（`synopsis.py:29`，`analyzer.py:736`）。
- Token 實測：Analyzer 單對 in+out ch avg 23314 / p95 60897 / max 66728（最肥 user 65959 = known_context 膨脹）；Synopsizer max 8797；Dialog max 3847。統掃 delta 僅 +digest 輸出 ~375 ch；合併不推過 100k，真風險為既有 known_context 膨脹（design 後續加截斷）。

## Decisions（2026-09-05 用戶確認）

- D1 計數口徑：配額按邏輯請求計，物理批切不計。例：第2章現狀物理 12（digest 1 + analyzer 1 + dialog 約10批）→ 新口徑邏輯 2（統掃 1 + 對話 1）。
- D2 合併原則：prompt 不衝突就合為 1 次；定檔 staged 2-req（統掃 digest+analysis 同一 JSON，dialog 獨立二批）。1-req 全包拒（dialog 需 bible 先行，時序死結）。
- D3 Glossary 定案：不進統掃；翻譯後同章多批自己合為一批（try + audit）。
- D4 試點：離線 3 章，不動管線；順序長 > 中 > 短：ch3 第二章（41515字）> ch14 第八章（23686字）> ch2 第一章（15299字）。
- D5 管線遷移（2-req 統掃+對話）：試點 PASS 後批准；1-req 全包拒（白名單自引用/輸出爆炸/別名一致性，2026-09-06 決策）；草案見 `research/unified-scan-prompt-draft.md`。

## Requirements

- R1：每章預掃邏輯請求 ≤3，目標 1–2（統掃 1 + 對話 1）。`chapter_analysis + source_digest` 兩大產出保留（下游翻譯 prompt 依賴）。
- R2：輸出契約不降級：`characters/terms/style_note+6風格鍵`（analyzer）、`source_digest≤200字`（synopsizer）、對話 `speaker白名單+conf` 語義保留。
- R3：冪等/續跑不破：fingerprint、狀態機、digest-only、byte-identical（concurrency=1）語義保留或遷移（管線遷移任務落實）。
- R4：失敗域不放大：統掃失敗回退拆形重試；JSON 截斷即 falsify。
- R5：成本實證：3 章對照表（請求數/輸入 ch/輸出完整率/欄位齊全率）進 `research/pilot-3chapters.md`。

## Acceptance Criteria

- [x] prd/design/implement 三件套評審通過（試點+管線遷移同任務完成，用戶 2026-09-06 決策）。
- [x] 3 章試點：JSON 解析 3/3 成功，characters/terms 召回 ≥ 現狀 90%，digest 非空且 ≤200 字。
- [ ] 現有迴歸測試全綠；prompt 模板不新增專門單元測試（只靠既有迴歸守衛）。【未達：3 既有敗（2 docx + 1 term_type_guide DATE），乾淨樹復算確認非本任務引入】
- [x] 更新 `.trellis/spec/backend/` 相關契約（如有新約定）。【§13 統掃合併已落 `chapter-bible-reconcile.md`】

## Out of Scope

- 翻譯主體（Translator/Polisher/Reviewer）請求合併。
- 換 model/provider、調 tier 價格策略。
- Glossary 歷史對齊（`_align_with_first_occurrences`）重設計。
- book 級 reduce（canonical/vote_merge/`book_synopsis`）。

## Technical Notes

- 統掃設計見 `design.md`（tier cheap、輸入同 analyzer 窗、輸出單 JSON 十欄）；執行見 `implement.md`。
