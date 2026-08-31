# 技術設計 — Analyzer 分析狀態化 + understand 可續跑

> 對應 prd.md R1（狀態機）/ R2（understand 命令）。證據基於本倉庫實讀：
> `understanding.py` / `analyzer.py` / `preparation.py` / `orchestrator.py` / `cli.py`。

## 1. 邊界與契約

- **寫入者**：`UnderstandingService._map_chapter_evidence`（`understanding.py:125-234`）是
  逐章 `chapter_analysis` 的唯一寫入點。狀態機就加在這裡 + 新增 `_classify_chapter_analysis`
  純函數（判定 valid / suspect_empty）。
- **恢復執行者**：`Analyzer.analyze_chapter`（`analyzer.py:585-640`）已做 EmptyContentError
  半窗口重投；本設計在其外層加「第二級恢復」——`suspect_empty` 章由
  `UnderstandingService` 觸發一次「換設定重投」（縮短輸入 4000 或關 thinking），仍空 →
  `empty_confirmed`。
- **`understand` 命令**：CLI 新增 `trans-novel understand`，調 `Orchestrator` 新方法
  `run_understanding`（跑完整 `ensure_understanding` = `UnderstandingService.build`），
  取 `store.lock()`，支持 `--chapters`。

## 2. 狀態機（R1）

### 2.1 狀態定義（存於 `chapter.meta["chapter_analysis_status"]`）

```
pending          尚未分析（明確不持久化，或另加 in_flight 標記；崩潰於請求後、落盤前可區分）
valid            風格鍵有實值 或 style_note 有值（角色/術語可空）
suspect_empty    敘事章「可解析回應 + 經准入後全空」（非網路/timeout/JSON 解析失敗）
empty_confirmed  換設定重投 1 次後仍空（保留可見警告；正常 build() 0 請求）
failed           網路/timeout/JSON 解析/EmptyContentError 等（附 failure_kind）
```

**P0 修訂（Oracle #1/#2）**：
- `failed` 現無法產生：`analyze_chapter` 吞掉非 `EmptyContentError` 例外並回 `{}`
  （`analyzer.py:616-640`）。修法：Analyzer 回傳帶 **outcome**：`scope | failure_kind |
  physical_request_count`，外層依此判定 `failed` vs `empty_confirmed`。
- `empty_confirmed` 只表示「取得可解析回應、且兩次經准入後全空」；網路/timeout/JSON 解析/
  `EmptyContentError` 一律 `failed`（附 `failure_kind`）。

### 2.2 指紋（P1 修訂：含完整 prompt 輸入）

- `source_window_fingerprint` = `sha256(實際送入文字 src[:8000])`（`src` 必須與
  `understanding.py:167` 實際送入文字一致）。
- `analyzer_profile_fingerprint` = **canonical JSON hash**，含：provider、model identity
  （base_url）、tier、thinking/reasoning、全域/逐 tier `sampling` 七鍵、`max_tokens`、
  prompt/template 版本、`source_lang`/`target_lang`。
  證據：溫度不在 tier `options`，而在全域/逐 tier `sampling`（`config.py:132-154,238-249`）。
- 重跑時任一指紋與落盤值不符 → 該章分析失效、重投（覆蓋舊結果）。
- 動態上下文（`known_context`、`book_brief`、NER 內聯規則）若 hash 完整內容，前章 evidence 改動
  會連鎖失效後章（cascade 成本）；**明定不因 context 變更重跑**，只 hash 其指紋欄位。

### 2.3 有界恢復流程（單一 retry owner，P0 修訂）

**P0 修訂（Oracle #2 兩級重試衝突）**：現有 `analyze_chapter` 已可能 2 次請求（8000→4000 半窗口
重投，`analyzer.py:616-636`）。若外層再 recover，一次操作達 4 次，與「恰 1 次 / ≤2 次」矛盾。

**修法：只留一個 retry owner = `UnderstandingService` 管 physical request budget**：
- `Analyzer` 提供「單次、指定 window、指定 profile」的呼叫（`analyze_chapter_once(src, window, profile)`），
  不再內建半窗口重投（把重投決策上提給 UnderstandingService）。
- 每個 recovery epoch 最多 **2 個 HTTP 請求**（首次 8000 + 換設定 4000）。
- 流程（`_map_chapter_evidence` 內）：
  1. 讀章：`empty_confirmed` 且指紋未變 → 跳過（0 請求）。
  2. `valid` 且指紋未變 → 跳過（冪等）。
  3. 首次 / 指紋變 / `empty_confirmed` 且 `retry_empty_confirmed=True` → 跑 recovery epoch：
     - 請求 1：`analyze_chapter_once(src[:8000], profile)`。
     - 判定 `_classify_chapter_analysis(outcome)`：
       - `valid`（風格鍵或 style_note 有值）→ 落盤 `valid`。
       - `suspect_empty`（可解析 + 准入後全空）→ 請求 2：`analyze_chapter_once(src[:4000],
         換設定 profile)`；仍空 → `empty_confirmed`（`attempts=2`，log `analyzer_empty_confirmed`）。
       - `failed`（failure_kind 非空）→ 落盤 `failed`。
  4. 記 `source_window_fingerprint` + `analyzer_profile_fingerprint` + `attempts` 到 `chapter.meta`。

### 2.4 `understand` 命令（R2，P0/P1 修訂）

- CLI：`trans-novel understand <book> [--chapters 2,3,6,11,12]`。
- 實現：`cli.py` 新增 `_understand_impl` + `@app.command`；調 `Orchestrator.run_understanding`。
- `run_understanding`（`orchestrator.py` 新增）：`prepare` → `store.lock()` 內跑完整
  `ensure_understanding`（= `UnderstandingService.build` 完整路徑，含 migrate/finalize/glossary
  同步）→ 落 usage/metrics。
- **P0 修訂（Oracle #1）**：引入單一 `UnderstandingRunOptions(chapter_indices, retry_empty_confirmed)`：
  - `translate`/`prepare` 路徑：**不顯式傳 False**——對無狀態舊資料保持原判定（`understanding.py:164-166`
    六鍵存在即跳過），不寫 migration 欄位，保持 byte-identical（對齊 `tests/test_orchestrator_contract.py:89-100`
    既有 mock 契約）。
  - `understand` 路徑：傳 `chapter_indices`（`--chapters` 解析）+ `retry_empty_confirmed=True`（默認 force，
    主上定案，無 `--force` 參數）。
- **P1 修訂（Oracle #5）**：完整 `build()` 的全局副作用（`_reconcile_bible` canonicalize/merge、
  `_finalize_style` vote、缺 synopsis 時生成）是**全書級**，非逐章。驗收改為可觀測：
  - 未選章的 `Analyzer.analyze_chapter_once` 呼叫數 = 0。
  - 全書 merge/synopsis 的 LLM 請求：digest 命中時 = 0（`_reconcile_bible` digest-hit 跳過，
    `understanding.py:1009-1012`）。
- **P1 修訂（Oracle #4，_classify 判定）**：`_classify_chapter_analysis` 輸入含
  `raw_response_nonempty`、`accepted_claim_count`、`meaningful_style_count`、`style_note`；
  `suspect_empty` 僅限「可解析、schema 合法、模型明確全空」；`all_claims_rejected` 記為獨立失敗原因
  （`analyzer.py:451-472` 准入閘丟未命中 source 的 claims）。

## 3. 資料流

```
understand CLI → Orchestrator.run_understanding
  → prepare → store.lock() → ensure_understanding(UnderstandingRunOptions)
    → UnderstandingService.build(store, options)
      → _map_chapter_evidence（狀態機 + 指紋 + 單一 retry owner 有界恢復）
      → _finalize_bible / _finalize_style / glossary 同步（完整 build，非半截）
```

- `translate` / `prepare` 路徑：`build()` 對無狀態舊資料保持原判定（六鍵存在即跳過），
  不寫 migration 欄位、不顯式傳 False（P0-1 修訂，保持 byte-identical）。
- `understand` 路徑：`UnderstandingRunOptions(chapter_indices, retry_empty_confirmed=True)`
  只對指定章做 recovery epoch（每 epoch ≤2 請求）。

## 4. Trade-offs

- **單一 retry owner（UnderstandingService 管預算）**（P0-2 修訂）：`Analyzer.analyze_chapter_once`
  做單次呼叫（指定 window/profile），重投決策上提，避免兩級重試達 4 次請求的衝突。
- **`UnderstandingRunOptions` 單一選項物件**（P0-1 修訂）：`translate`/`prepare` 不顯式傳 False，
  對無狀態舊資料保持原判定；`understand` 傳 `chapter_indices` + `retry_empty_confirmed`。
- **指紋存 chapter.meta**（而非獨立檔）：與 `source_digest` 同層，隨章落盤，續跑天然可恢復。
- **指紋含完整 prompt 輸入**（P1 修訂）：`analyzer_profile_fingerprint` 含 provider/model/tier/
  thinking/sampling/max_tokens/prompt version/src/tgt；動態上下文（known_context/book_brief/NER 規則）
  明定不因 context 變更重跑（避免 cascade 失效）。
- **`_classify` 純函數**：`_classify_chapter_analysis(outcome)` 讀 `raw_response_nonempty` +
  `accepted_claim_count` + `meaningful_style_count` + `style_note`，不碰 LLM，易測。

## 5. 相容性 / 回滾

- 舊章無狀態欄位 → 視為 `pending`（首次分析）。
- 回滾：狀態欄位為附加 meta，刪除即回舊行為；`understand` 命令可獨立移除。
- 不影響 `translate` / `prepare` 既有冪等（`retry_empty=False` 路徑 byte-identical）。

## 6. Rollout

- 補跑現行書：`trans-novel understand <book> --chapters 2,3,6,11,12`（ch2 已譯，補章級證據；
  ch2 是否重譯由主上決定，不屬本任務）。
