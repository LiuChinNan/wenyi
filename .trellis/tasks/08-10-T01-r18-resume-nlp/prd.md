# PRD — 已 prepared 書補跑 prepare --nlp

## Goal
讓 `prepare --nlp` 對「已 prepared（manifest 存在）但缺 nlp 檔」的書也能補跑 NLP 標註，不必刪 state 或從頭重 prepare。

## Background（證據）
- `orchestrator.py:511-513` `store.exists()` 續跑分支直接 `return store`，`--nlp` 只在「新書首次 prepare」觸發（`:571-572` `if nlp: self._run_nlp_annotate`）。
- 實測：兩本已 prepared 書跑 `prepare --nlp` 不產 `nlp/` 目錄（handoff + 本次 e2e 證實）；全新書則正常產出 `nlp/ch*.nlp.json`。

## Requirements
1. `prepare --nlp` 在續跑（manifest 存在）時，若 `nlp/` 缺檔或章節不完整，仍執行 `_run_nlp_annotate`（僅補缺失章節，已存在 skip）。
2. `prepare` 無 `--nlp`：續跑行為不變（不產 nlp）。
3. 新書首次 `prepare --nlp`：行為不變（全章標註）。
4. 冪等：nlp 檔已齊全時重跑不重複解析。

## Acceptance Criteria
- [ ] 已 prepared 書（無 `nlp/`）跑 `prepare --nlp` → 產出 `nlp/ch*.nlp.json` + events 有 `nlp_parse_completed`。
- [ ] 同上書重跑 → 不重複解析（skip 已存在），或無新寫入。
- [ ] 已 prepared 書跑 `prepare`（無 `--nlp`）→ 不產 nlp（行為不變）。
- [ ] 全套件測試（含 `test_nlp.py` / `test_nlp_real.py`）仍綠。

## Out of Scope
- 不改 NLP 模型選擇邏輯（那是 `nlp-config-params` 任務）。
- 不重跑 translate / review。
- 不影響 `r18-register-keep` 主交付（本 task 是其 child follow-up）。

## Deferred from r18-register-keep oracle review（2026-08-10, session `ora-1`）
- **P1a — sidecar schema_version + source digest + `SourceAnalysisRecord` 基礎**：`prepare --nlp` 落盤的 `nlp/chN.nlp.json` 目前只記 chapter/lang/model，無版本/源身份 → 源文改邊界或模型切換後舊檔可被靜默誤用。本 task 負責 sidecar lifecycle：落盤記 source-only digest + `schema_version` + analyzer id；讀取時校驗，不符即視為缺失重跑。
- **A-framework 最小 DRY 例外**：orchestrator 兩處 `load_nlp_chapter(...).get("lexical_evidence")`（`:1536-1538`、`:1603-1606`）合併為單一投影函式（現為 `_load_lexical_evidence`），由本 task 一併收掉（屬 sidecar 契約定型的一部分）。
- 來源：`ora-1 / ses_0141ffbceffea8NLYkaHmZNSDI`。本 task 是 sidecar 契約 owner；正式 record 模型在此定型，供 `nlp-sentence-split` / `nlp-config-params` 共用。
