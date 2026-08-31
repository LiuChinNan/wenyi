# Analyzer 分析狀態化 + understand 可續跑

## Goal

修復「分析失敗被序列化成分析完成且無證據」的主病（Oracle 裁決）：把逐章
分析結果**狀態化**（狀態機 + 指紋 + 有界恢復），並提供獨立、可續跑、可再進入的
`understand` 命令補跑空分析章（ch2/ch3/ch6/ch11/ch12）。

本任務 = handoff §3 收斂計畫的 Commit 1 + Commit 2（Option C，單任務兩 commit）。
Commit 3（OpenCC 正字法）不在本任務。

## 背景（實證）

- 主病根因鏈（handoff §2.B）：Analyzer（cheap tier）燒預算 → `finish_reason=stop`、
  content 8-11 字、回合法但全空 JSON → `normalize_chapter_evidence()` 補滿 6 風格鍵 →
  `_map_chapter_evidence`（`understanding.py:164-166`）的冪等檢查 `all(k in ca for k in
  _STYLE_KEYS)` **只看 key 存在** → 空分析被當完整分析永久快取、重跑跳過。
- 受害章：ch2/ch3/ch6/ch11/ch12（`meta.chapter_analysis` 全空）。
- 現行 `analyze_chapter`（`analyzer.py:585`）已有 EmptyContentError 半窗口重投
  （8000→4000），但重投仍空時無狀態記錄，重跑仍跳過。

## Requirements

### R1 — 分析結果狀態機（Commit 1，單一 retry owner）
- 每章分析帶狀態：`pending / valid / suspect_empty / empty_confirmed / failed`。
  - `failed` 須可產生：`Analyzer.analyze_chapter_once` 回傳 **outcome**（`scope` /
    `failure_kind` / `physical_request_count`），不吞例外回 `{}`。
  - `empty_confirmed` 只表示「可解析回應 + 經准入後全空」；網路/timeout/JSON 解析/
    `EmptyContentError` → `failed`（附 `failure_kind`）。
- 每章記錄 `source_window_fingerprint`（sha256 實際 src[:8000]）+ `analyzer_profile_fingerprint`
  （canonical JSON hash：provider / model / tier / thinking / sampling 七鍵 / max_tokens /
  prompt 版本 / src / tgt）+ `attempts` 計數。
- 判定（純函數 `_classify_chapter_analysis(outcome)`）：輸入含 `raw_response_nonempty` +
  `accepted_claim_count` + `meaningful_style_count` + `style_note`；風格鍵或 style_note 有實值、
  角色/術語空 → 仍 `valid`；敘事章可解析 + 准入後全空 → `suspect_empty`。
- 有界恢復（**單一 retry owner = `UnderstandingService` 管 physical request budget**）：
  `suspect_empty` → 換設定重投 1 次（`analyze_chapter_once(src[:4000], 換設定 profile）；
  仍空 → `empty_confirmed`。**每個 recovery epoch 最多 2 個 HTTP 請求**（首次 8000 + 換設定 4000）。
- 指紋失效：章源文 / analyzer prompt / 採樣 / thinking / provider / model 變動 → 指紋變 →
  舊分析失效、重跑。動態上下文（known_context / book_brief / NER 規則）明定不因 context 變更重跑。
- 冪等：`build()` 正常重跑時，`empty_confirmed` 章 0 次 LLM 請求（不重燒）。

### R2 — `understand` 獨立命令（Commit 2，建在狀態化之上）
- 新 CLI 子命令 `trans-novel understand <book> [--chapters ...]`。
- 必須跑**完整** `UnderstandingService.build()`（含 migrate/finalize/glossary 同步，
  `understanding.py:56-123`），**不可**只跑 `_map_chapter_evidence` 半截（會留新章證據 +
  過期 bible）。
- 需取得 run lock（`store.lock()`）。
- **默認即 force 行為（主上定案）**：`understand` 無 `--force` 參數；以
  `UnderstandingRunOptions(chapter_indices, retry_empty_confirmed=True)` 傳入 `build()`；默認重試
  `empty_confirmed` 章（可再進入、可續跑）。`--chapters 2,3,6,11,12` 可指定章。
- **未選章 0 請求**：未指定的章 `Analyzer.analyze_chapter_once` 呼叫數 = 0；全書 merge/synopsis
  屬全局副作用，digest 命中時 0 請求（`understanding.py:1009-1012`）。

## Constraints

- 不改動現有 `prepare` / `translate` 的 `ensure_understanding` 路徑行為（保持 byte-identical
  冪等契約）。
- 遵守 LLM-OUTPUT-PRESERVATION：除 glossary SSOT 鍵外，不因長度丟棄 LLM 輸出。
- 遵守 AGENTS.md 全域最小化修改：不加多餘功能、不做無關重構。
- 遵守 Git 硬門檻：預設禁止 commit，commit message 寫入 `./git_commit_msg`。

## Acceptance Criteria

- [ ] 狀態機：`failed` 可產生（`Analyzer.analyze_chapter_once` 回傳 outcome，不吞例外）；
      `suspect_empty` 章換設定重投 1 次；**每個 recovery epoch 最多 2 個 HTTP 請求**
      （單一 retry owner，UnderstandingService 管預算）；`empty_confirmed` 章在 `build()` 正常重跑
      = 0 次 LLM 請求。
- [ ] 指紋：`source_window_fingerprint`（sha256 實際 src[:8000]）或
      `analyzer_profile_fingerprint`（provider/model/tier/thinking/sampling/max_tokens/prompt 版本/
      src/tgt）變 → 舊分析失效、重跑。
- [ ] 無狀態舊章：`translate`/`prepare` 路徑保持原判定（六鍵存在即跳過），不顯式傳 False、
      不寫 migration 欄位（byte-identical）。
- [ ] `understand` 命令存在，跑完整 `build()`（`UnderstandingRunOptions(chapter_indices,
      retry_empty_confirmed=True)`），取 run lock，默認重試 `empty_confirmed` 章；`--chapters`
      可限定範圍；**未選章 `analyze_chapter_once` 呼叫數 = 0**；全書 merge/synopsis digest 命中時
      0 請求。
- [ ] 建 fixture：模擬「非空合法 JSON 但全空」回應（exact-two-request fixture），驗證 `suspect_empty`
      判定 + recovery epoch ≤2 請求。
- [ ] `uv run pytest tests/test_analyzer_recovery.py tests/test_orchestrator.py tests/test_cli.py -q`
      全綠。
- [ ] `uv run ruff check trans_novel tests` 無新問題。
- [ ] 兩個 commit：Commit 1（狀態化+恢復）+ Commit 2（understand 命令）；message 草稿寫入
      `./git_commit_msg`，不執行 commit。

## Notes

- 停損規則（handoff §3）：新 analyzer profile 前 10 樣本 ≥3 次 `suspect_empty` → 停用該
  profile（屬另案實驗，本任務只建機制）。
- 本任務不含 OpenCC 正字法（Commit 3）與 thinking/溫度實驗（另案）。
