# 執行計畫 — Analyzer 分析狀態化 + understand 可續跑

> 依 design.md §2/§3。兩個 commit，順序執行。

## Commit 1 — 分析結果狀態化 + 有界恢復（單一 retry owner）

> P0 修訂（Oracle #1/#2）：只留一個 retry owner（UnderstandingService 管 physical request budget）；
> `Analyzer` 提供單次呼叫；每個 recovery epoch ≤2 個 HTTP 請求；`failed` 狀態可產生（Analyzer
> 回傳 outcome，不吞例外）。

- [ ] 1.1 建 fixture：模擬「非空合法 JSON 但全空」回應（fake LLM 回 `{"characters":[],
      "terms":[], "style_note":"", <6 風格鍵="">`），寫入 `tests/test_analyzer_recovery.py`。
- [ ] 1.2 `analyzer.py`：把 `analyze_chapter` 的半窗口重投上提——新增
      `analyze_chapter_once(src, window, profile)` 單次呼叫（不做內建重投）；回傳 **outcome**
      （`scope` / `failure_kind` / `physical_request_count`），不吞例外回 `{}`（讓 `failed` 可產生）。
- [ ] 1.3 `understanding.py`：`_map_chapter_evidence` 加狀態機（單一 retry owner 管預算）：
      - 新增純函數 `_classify_chapter_analysis(outcome)`，輸入含 `raw_response_nonempty` +
        `accepted_claim_count` + `meaningful_style_count` + `style_note` → valid / suspect_empty /
        failed。
      - 每章寫 `chapter.meta["chapter_analysis_status"]` + `source_window_fingerprint` +
        `analyzer_profile_fingerprint` + `attempts`。
      - 重跑時指紋變 → 舊分析失效重投；`empty_confirmed` 且指紋未變 → 跳過（0 請求）。
      - recovery epoch：請求 1 = `analyze_chapter_once(src[:8000], profile)`；判定 `suspect_empty`
        → 請求 2 = `analyze_chapter_once(src[:4000], 換設定 profile)`；仍空 → `empty_confirmed`
        （`attempts=2`，log `analyzer_empty_confirmed`）。**每 epoch 最多 2 請求**。
- [ ] 1.4 指紋：`source_window_fingerprint = sha256(實際 src[:8000])`；`analyzer_profile_fingerprint`
      = canonical JSON hash（provider/model/tier/thinking/sampling/max_tokens/prompt version/src/tgt）。
      動態上下文（known_context/book_brief/NER 規則）明定不因 context 變更重跑。
- [ ] 1.5 `build()` 加 `UnderstandingRunOptions` 參數（替代 `retry_empty` 布林）；`translate`/`prepare`
      路徑對無狀態舊資料保持原判定（六鍵存在即跳過，`understanding.py:164-166`），**不顯式傳 False**、
      不寫 migration 欄位（保持 byte-identical，對齊 `tests/test_orchestrator_contract.py:89-100`）。
- [ ] 1.6 驗收：`uv run pytest tests/test_analyzer_recovery.py tests/test_orchestrator.py -q` 全綠；
      `uv run ruff check trans_novel tests`。
      斷言：同一 recovery epoch 最多 2 個 HTTP 請求（exact-two-request fixture）；`empty_confirmed`
      章在 `build()` 重跑 0 請求；無狀態舊章保持原判定不重燒。

## Commit 2 — `understand` 獨立可續跑命令（UnderstandingRunOptions）

> P0/P1 修訂（Oracle #1/#5）：用 `UnderstandingRunOptions(chapter_indices, retry_empty_confirmed)`
> 傳入 `build()`；未選章 `analyze_chapter_once` 呼叫數 = 0；全書 merge/synopsis 副作用另列
> （digest 命中時 0 請求）。

- [ ] 2.1 `orchestrator.py`：新增 `run_understanding(input_path, chapters=None, progress=None)`：
      `prepare` → `store.lock()` 內組 `UnderstandingRunOptions(chapter_indices=chapters,
      retry_empty_confirmed=True)` 傳入 `ensure_understanding`（= `build` 完整路徑，含 migrate/
      finalize/glossary 同步）。
- [ ] 2.2 `cli.py`：新增 `_understand_impl` + `@app.command` `understand`（主要流程面板），
      參數 `input`（書檔）+ `--chapters`（逗號分隔章號，如 `2,3,6,11,12`）。無 `--force` 參數
      （默認 force 行為，主上定案）。
- [ ] 2.3 `understand` 對 `empty_confirmed` 章默認重試（`retry_empty_confirmed=True`）；`--chapters`
      限定時只對指定章做 recovery epoch；**未選章 `Analyzer.analyze_chapter_once` 呼叫數 = 0**。
- [ ] 2.4 全書 merge/synopsis 副作用（`_reconcile_bible` / `_finalize_style` / synopsis）：digest 命中
      時 0 請求（`understanding.py:1009-1012`），需在測試中單獨斷言。
- [ ] 2.5 驗收：`uv run trans-novel understand <book> --chapters 2,3,6,11,12` 後全書 reconcile/
      finalize 完成；`uv run pytest tests/test_cli.py -q` 全綠。

## 提交前（Phase 3.4）

- [ ] 兩個 commit message 草稿寫入 `./git_commit_msg`（Commit 1 + Commit 2 各一條）。
- [ ] **不執行 commit**（AGENTS.md 硬門檻：預設禁止 commit）。

## 驗證命令（收斂）

```bash
uv run pytest tests/test_analyzer_recovery.py tests/test_orchestrator.py tests/test_cli.py -q
uv run ruff check trans_novel tests
```

## Rollback 點

- Commit 1 與 Commit 2 各自獨立可回滾（`git revert`）。狀態欄位為附加 meta，刪除即回舊行為。
- `understand` 命令可獨立移除，不影響 `prepare` / `translate`。
