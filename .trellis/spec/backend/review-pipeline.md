# Review Pipeline — ReviewService 純路徑契約

> 2026-08-30 定型（任務 `08-29-merge-v04-commands` B1）。`review` 命令不再經
> `Orchestrator` legacy callback，`ReviewService` 為唯一執行路徑；`_review_chapter`
> 標 `DEPRECATED` 待 unify 刪除。

---

## 1. Scope / Trigger

- 觸發：改動 review 命令入口、逐章审校邏輯、glossary 注入範圍、review 目錄產物時必讀。
- 屬跨層契約（CLI ↔ ReviewService ↔ agents/reviewer ↔ reviews/ 持久化）。

## 2. Signatures

```python
# trans_novel/cli.py — review 命令（2026-08-30 起直呼 service，不再用 Orchestrator）
config = _load_config()
runtime = PipelineRuntime(config, client=build_client(config))
review = ReviewService(runtime)
store = _runstore_for(config, input)
with store.lock():
    prep.activate(store)
    terms = review.session_terms(store)
    outcome = review.run_session(store, terms, chapter=chapter, progress=cb)

# trans_novel/pipeline/review_workflow.py — ReviewService
class ReviewService:
    def run_session(self, store, all_terms, *, progress=None, chapter=None) -> ReviewOutcome
    def review_chapter(self, text_segs, terms, *, chapter_index=None, evidence=None,
                       debug=None, target_overrides=None, review_round=None,
                       on_chunk_finished=None) -> list[dict]
# 注意：review_chapter_fn 可注入縫已移除（2026-08-30）；sole path = self.review_chapter

# trans_novel/pipeline/orchestrator.py — legacy（已 DEPRECATED）
def _review_chapter(...) ...   # DEPRECATED，待 unify 刪除
def run_review(...) ...        # 保留（translate --steps review 用），內部已走 ReviewService
```

## 3. Contracts

| 欄位/行為 | 契約 |
|---|---|
| 執行路徑 | `review` 命令 → `ReviewService.run_session` → `review_round` → `self.review_chapter`（無 legacy callback） |
| shadow overlay | 正式 chapter/manifest/glossary **永不修改**；每輪 Fix 只更新記憶體 overlay + 本次 reviews/ 目錄 |
| `run_session` 每次 | 獨立一輪 Review（不跳過已完成，總新建目錄）；斷點續跑靠 `ReviewRunStore.find_resumable`（digest+config+glossary 指紋一致） |
| glossary 注入範圍 | **chapter 級**：`review_round`（review_workflow.py:360-364）在 `glossary_scope=="chapter"` 時 `term_snapshot = GlossaryStore.terms_in(all_terms, 章源文)`，傳給 `review_chapter` 逐 chunk 使用（**非 chunk 級再裁剪**，見 §6 Gotcha） |
| 目錄產物 | `reviews/<id>/` 含 `events.jsonl` / `result.json` / `rounds/` / `usage.json` / **`chunks/`**（service `review_chapter` 寫的逐 chunk 診斷） |
| `consistency_qa` / `backtranslate_sample` | `review` 命令**不再執行**（舊 `Orchestrator.run_review` 有；2026-08-30 直呼 service 後移除）——**降 LLM 成本，符合 auto-merge 方針**；若需保留需顯式開關 |

## 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| 章未 DONE（`--chapter`） | `ValueError`（run_session:714-718） |
| 全書有未翻譯章 | `ValueError`（run_session:719-730） |
| JSON 畸形 chunk 輸出 | 遞歸拆半重試，單段按配置有限重試；越界 index 丟棄 |
| reviewer 拋錯 | 記 initial trace failed + raise（review_workflow.py:1556-1564） |
| 已完成的 chunk（斷點續跑） | `debug.is_chunk_done` → 直接合併快取，不重跑 LLM |

## 5. Good / Base / Bad Cases

- **Good**：全書 DONE → `review` 跑 shadow review → `result.json` 寫入、正式 chapter 不變。
- **Base**：`--chapter N` → 只送審該章段落，證據索引仍全書。
- **Bad**（禁止）：service 反向導回 façade（`ReviewService` 呼叫 `Orchestrator._review_chapter`）——
  已在 2026-08-30 移除，勿復活。

## 5.1 Review Agent Loop 續跑契約（2026-08-31，oracle P0-2）

> 來源：oracle 審查 P0-2——`review_loop.py` 續跑路徑中，已快取 turn 缺
> `evidence_results` 時，重執行證據後**未回寫本地變數**，下一輪 LLM 收到
> `null` 證據；未完成 turn（無 `raw_response`）仍追加 `{"content": None}` 給
> provider。

- **契約**：
  - 已快取 turn 有 `raw_response` 但無 `evidence_results` → 重執行證據請求，
    結果**必須回寫** `cached_results`（`review_loop.py:182` 附近），後續
    `evidence_message` 與 `allowed_refs` 用新結果。
  - 已快取 turn 無 `raw_response`（in-flight 中斷）→ **不追加** assistant 訊息；
    該 turn 在下一輪重新發起 LLM 請求。
  - 已解析 final turn（`parsed.action == "final"`）→ 跳過 LLM 調用，直接
    `validate_final` 落盤結果（`review_loop.py` 約 216 行起）。
- **實證**：`tests/test_review_agent.py::TestReviewAgentLoop` 的 `test_run_resumes_parsed_final_turn_without_calls`
  與 `test_run_resumes_reexecutes_evidence_without_llm_call` 兩條測試釘住上述行為。

## 6. Tests Required

- `tests/test_orchestrator.py::TestReviewReporting::test_review_saves_unified_result_and_round_diagnostics`：
  斷言 `review_dir` 頂層 = `{events.jsonl, result.json, rounds, usage.json, chunks}`（**含 `chunks/`**，
  2026-08-30 修復——service 路徑寫 chunks，legacy 不寫）。
- patch 目標：`patch.object(orch._review, "review_chapter", ...)`（改指 service；舊
  `patch.object(orch, "_review_chapter", ...)` 已失效，因 callback 縫已移除）。
- `tests/test_review_agent.py::TestReviewAgentLoop::test_run_resumes_*`：**3 個既有失敗**
  （`saved["turns"]` 2!=1）——baseline 既有，非本 task 回歸，勿當新失敗。

## 7. Wrong vs Correct

#### Wrong
```python
# 復活 legacy callback：service 被強制導回 Orchestrator legacy 實現
self._review.review_chapter_fn = lambda segs, terms, **kw: self._review_chapter(segs, terms, **kw)
```
#### Correct
```python
# ReviewService 自身實現為唯一路徑；無注入縫
review = ReviewService(runtime)
outcome = review.run_session(store, terms, chapter=..., progress=...)
```

## Gotcha: review 命令不再執行 consistency_qa（2026-08-30）

> **Warning**: 舊 `Orchestrator.run_review` 會依 config 執行跨章一致性收尾 QA 與回譯抽檢；
> 2026-08-30 `review` 命令直呼 `ReviewService.run_session` 後**不再執行**（config
> `consistency_qa` 對 review 命令失效）。這是刻意的降本行為（LLM auto-merge 方針），
> 但屬行為變化——若日後需要，須加顯式低成本開關，勿靜默依賴 config。

## Gotcha: glossary chapter 級裁剪 vs legacy chunk 級

> **Warning**: legacy `_review_chapter`（orchestrator.py:370）在章級基礎上**再**做 chunk 級
> 裁剪 `terms_in(terms, chunk源文)`；service `review_chapter` 直接用章級 `term_snapshot`
> （review_workflow.py:1553）。差異：每 chunk 注入的是整章詞表（非僅命中該 chunk 的子集）。
> 對詞條多的章是 token 略增，但**有界於章、非全書**（state 實證：ch20 只傳 4 條），且更貼
> `glossary_scope=chapter` 配置語意。勿以「全量注入」誤報——全書詞表只在
> `glossary_scope != "chapter"` 時才進 prompt。