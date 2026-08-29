# PRD — 已 prepared 書補跑 prepare --nlp + NLP sidecar 契約定型

> 狀態：**已落地**（2026-08-11）。sidecar 契約已定型為 `[定]`，寫入
> `.trellis/spec/backend/flow-diagrams.md` 附錄。本檔記錄：任務動機、已落地契約的
> 精確行為、驗證證據、以及 oracle 審查的決策軌跡（哪些被接受、哪些被駁回、為什麼）。
> 父任務：`08-11-prepare-nlp-loop`（meta；本 task 是 sidecar 契約 owner，供
> `nlp-sentence-split` / `nlp-config-params` / `prepare-nlp` 命令族共用）。

## Goal

讓 `prepare --nlp` 對「已 prepared（manifest 存在）但缺 nlp 檔」的書也能補跑 NLP
標註，不必刪 state 或從頭重 prepare。同時把 `nlp/ch{N}.nlp.json` 從「無版本、無源
身份」的裸檔升級為**可校驗的 sidecar**（schema_version + source digest + analyzer
id），杜絕舊檔被靜默誤用（源文改邊界或模型切換後仍被 extractor 當有效證據注入）。

## Background（證據，含已失效錨點更新）

- 原 bug（已修）：`orchestrator.py` 續跑分支 `store.exists()` 直接 `return store`，
  `--nlp` 只在「新書首次 prepare」觸發。實測：兩本已 prepared 書跑 `prepare --nlp`
  不產 `nlp/` 目錄（handoff + e2e 證實）；全新書則正常產出 `nlp/ch*.nlp.json`。
- **錨點更新（2026-08-11 落地後）**：續跑分支現於 orchestrator.py:540-546，`nlp`
  參數時以 manifest 的 `source_lang` 為準覆蓋 doc（config 可能仍為 auto）→ 呼叫
  `_run_nlp_annotate`；新書路徑的 nlp 觸發在 :604-605。`_run_nlp_annotate` 本體
  :608-641；PDF 續跑專用 `_resume_nlp_annotate` :643-661（續跑時 doc 未載入，
  從 manifest + chapters/ 重建章節列表，`run_document` 內部跳過已有效章節）。
- **格式漂移實錘**：真實 nlp json（`sample_ja/nlp/ch0.nlp.json`）是舊 key
  `aggregate`（`nouns[].term/count`），非新版 `lexical_evidence` → 舊檔無
  `schema_version`，校驗即失效 → 視為缺失重跑（不靜默注入、不主動刪檔）。
- **真實書全部無 nlp/**：state/ 現存 4 本真實書皆無 `nlp/` 目錄（只有 sample_ja 有）
  ——補跑需求實錘。

## Requirements（原）

1. `prepare --nlp` 在續跑（manifest 存在）時，若 `nlp/` 缺檔或章節不完整，仍執行
   `_run_nlp_annotate`（僅補缺失章節，已存在 skip）。
2. `prepare` 無 `--nlp`：續跑行為不變（不產 nlp）。
3. 新書首次 `prepare --nlp`：行為不變（全章標註）。
4. 冪等：nlp 檔已齊全時重跑不重複解析。

## 已落地契約（[定]，2026-08-11）——本 task 的正式產物

### 寫入側（`HanLPRunner.run_document`，runner.py:141-178）

每個章節落盤 `nlp/ch{N}.nlp.json`，結構：

```json
{
  "chapter": 0,
  "source_lang": "ja",
  "analyzer_id": "<HanLP 模型註冊名 = HanLPRunner.analyzer_id>",
  "schema_version": 1,
  "source_digest": "<SHA-256 hex>",
  "segments": [{"index": 0, "tok": [...], "pos": [...], "ner": [...]}],
  "lexical_evidence": {"nouns": [...], "entities": [...]}
}
```

- `schema_version` = `NLP_SCHEMA_VERSION`（runstore.py:34，目前 1）——結構變更時遞增，
  舊版檔案視為過期重跑。
- `source_digest` = `source_chapter_digest(chapter)`（runstore.py:37-52）——**source-only**
  SHA-256：payload 固定為 `(chapter.index, text_index, segment.index, segment.source)`，
  不含譯文；源文改邊界或章節重排時 digest 改變 → 觸發 NLP 重跑。
- `analyzer_id` = HanLP 模型註冊名（runner.py `analyzer_id` property）——分析器身分軸；
  模型切換後舊檔視為過期。
- **冪等**：`run_document` 對已存在且校驗通過的章節 `continue` 跳過，不重複解析。

### 讀取側（單一 SSOT：`RunStore.nlp_chapter_is_valid`，runstore.py:304-340）

```python
def nlp_chapter_is_valid(self, ci, *, source_digest=None, analyzer_id, chapter_obj=None) -> bool
```

- 校驗項目：檔案存在且 dict、`schema_version == NLP_SCHEMA_VERSION`、
  `source_digest` 匹配（省略時由 `chapter_obj` 計算；兩者皆 None 自動載入章節）、
  `analyzer_id` 匹配。任一不符 → False → 呼叫端視為缺失重跑。
- `analyzer_id is None` → 直接無效（不支援語言不應消費舊 NLP 檔）。
- 讀取/解析例外（OSError / JSONDecodeError / TypeError）→ False（不崩潰）。

### 消費側（`Orchestrator._load_lexical_evidence`，orchestrator.py:372-390）

```python
def _load_lexical_evidence(self, store, chapter, *, chapter_obj=None) -> Any | None
```

- 委託 `nlp_chapter_is_valid`（單一 SSOT），通過才回傳 `lexical_evidence`，否則
  None → extractor 退化為不注入（對齊保證：結構性無效不靜默用舊資料）。
- 使用點（已更新錨點）：orchestrator.py:1590（`render_nlp_annotations(...)`）與
  :1658（translate 批次，`chapter_obj=chapter_obj`）——A-framework 最小 DRY 收掉
  原先兩處 `(store.load_nlp_chapter(...) or {}).get("lexical_evidence")` 解包。

## Acceptance Criteria（落地驗證）

- [x] 已 prepared 書（無 `nlp/`）跑 `prepare --nlp` → 產出 `nlp/ch*.nlp.json`
      + events 有 `nlp_parse_completed`。
- [x] 同上書重跑 → 不重複解析（skip 已存在、校驗通過的章節）。
- [x] 已 prepared 書跑 `prepare`（無 `--nlp`）→ 不產 nlp（行為不變）。
- [x] sidecar 三欄位（schema_version / source_digest / analyzer_id）寫入且讀取校驗通過；
      舊 `aggregate` key 檔（無 schema_version）被視為缺失重跑，不靜默注入、不主動刪。
- [x] 全套件測試綠（含 `test_nlp.py` / `test_nlp_real.py`）。

## Deferred from r18-register-keep oracle review（2026-08-10, session `ora-1`）

- **P1a — 最小 sidecar lifecycle：schema_version + source digest + analyzer_id 校驗**：
  `prepare --nlp` 落盤的 `nlp/chN.nlp.json` 原先只記 chapter/lang/model，無版本/源身份
  → 源文改邊界或模型切換後舊檔可被靜默誤用。本 task 落地最小 sidecar lifecycle：落盤記
  source-only digest + `schema_version` + analyzer id；讀取校驗，不符即視為缺失重跑。
  （Oracle review 2026-08-11：標題避免「SourceAnalysisRecord 基礎」措辭——本 task **不建**
  正式 record class，只加三欄位 + 校驗函式 + DRY 投影，見下「Oracle 審查決策軌跡」。）
- **A-framework 最小 DRY 例外**：orchestrator 兩處 `load_nlp_chapter(...).get("lexical_evidence")`
  解包合併為單一投影函式 `_load_lexical_evidence`（見上，屬 sidecar 契約定型的一部分，
  由本 task 收掉）。
- 來源：`ora-1 / ses_0141ffbceffea8NLYkaHmZNSDI`。

## Oracle 審查決策軌跡（哪些被駁回、為什麼——防未來 AI 重新引入）

- **正式 record class（`SourceAnalysisRecord` + 單一 evidence renderer）**：oracle 曾
  建議建立正式 persisted contract + 統一 renderer，**被資深工程師駁回為過大**。落地
  採最小 sidecar：不建 record class、不建 renderer，只加三個欄位 + 一個校驗函式 +
  一個 DRY 投影函式。
- **`load_source_evidence`（讀取+schema 驗證+identity 驗證+budget+render 五合一）**：
  同樣被駁回。落地只做「校驗 + 取 lexical_evidence」；budget/render 不進本 task。
- **駁回邏輯**：重部件正是 3 個新任務的基礎（`T02-nlp-config-params` config-driven
  model selection、`T04-nlp-sentence-split` sentence boundary、本 task digest/stale
  policy）——sidecar 只定義「如何知道這份分析是否過期」，分析內容本身的消費者各自負責。
- 更新後續 AIs 請讀：`.trellis/spec/backend/glossary-guidelines.md §3`（已對帳本契約，
  標明「被駁回 = 正式 record class / 五合一 renderer；已落地 = 三欄位 sidecar」）。

## Out of Scope

- 不改 NLP 模型選擇邏輯（那是 `nlp-config-params` 任務）。
- 不重跑 translate / review。
- 不建正式 `SourceAnalysisRecord` class / 單一 evidence renderer（Oracle 駁回，見上）。
- 不刪舊 `aggregate` key 檔（讀取層視為缺失即可）。
- 不影響 `r18-register-keep` 主交付（本 task 是其 child follow-up）。
