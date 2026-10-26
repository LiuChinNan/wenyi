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
| glossary 注入範圍 | **章級候選池 + chunk 級命中子集**：`review_round`（review_workflow.py:366-370）在 `glossary_scope=="chapter"` 時先取 `term_snapshot = GlossaryStore.terms_in(all_terms, 章源文)` 作候選池，再由 `review_chapter` 逐 chunk 以 `terms_in(候選池, 塊源文)` 取命中子集注入（2026-10-25 `review-budget-glossary-bloat` 修正；§6 Gotcha 為 LEGACY 敘述） |
| 請求預算 | `ledger = cfg.llm.max_tokens` 已配置時，粗分塊（`max_chars_per_batch * 3` 源文字元）之上再按 `input_budget_for(ledger, CLAMP_FLOOR)` 對**渲染後** prompt 折半（渲染與實送共用 `Reviewer.build_messages`）；單段仍超帳 → `ValueError` + `review_budget_impossible` 事件。ledger 未配置 → LEGACY 粗分、章級注入、byte 等價 |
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

## 5.2 Glossary target 污染 guard（2026-09-16）

### 1. Scope / Trigger

- Trigger：改動 `normalize_review_issues()`、review/fixer terminology consistency、或 glossary target 注入規則時必讀。
- 問題：review 會把 glossary target 當全書硬一致性；若 target 混入括號註釋、角色說明、敬稱/語氣，會經 consistency → arbitration → fixer 放大進正文。

### 2. Signatures

```python
# trans_novel/agents/review_loop.py
def classify_glossary_target_for_review(term: GlossaryTerm) -> tuple[str, str, str]:
    """回傳 (status, reason, action)：clean/keep 或 polluted/downgrade。"""

def normalize_review_issues(issues: list[dict], evidence: BookEvidenceIndex, ...) -> list[dict]:
    """kind='term' 且 canonical term 可解析時，污染 target 清空 consistency，
    並寫入 glossary_target_guard debug 欄位。"""
```

### 3. Contracts

- `glossary.target` 只代表 canonical identity 或固定 lexical mapping；不得承載敬稱、稱呼關係、語氣、韻律、角色說明或括號註釋。
- `normalize_review_issues()` 若遇 `consistency.kind == "term"` 且 term 判定 `polluted`，必須清空 `item["consistency"]`，避免產生 `term:glossary:*` hard key；同時保留 issue 本身並加 `glossary_target_guard` 供 debug。
- 括號污染：target 含全角/半角括號即視為污染候選（例：`大胸（乳首）`），review 不得據此硬推正文。
- PERSON 角色說明污染：僅 `term.type == "PERSON"` 時，target 含 `敘事者/第一人稱/角色/說明/注釋/註釋` 才視為污染。非 PERSON 的合法詞彙 target（如 `說明書`、`註釋`）不得被誤傷。
- source/aliases 敬稱/韻律 surface：`さん/くん/ちゃん/君/先生/女史/准教授`、`ぁぃぅぇぉ`、假名後長音、句末 `っ/ッ`、`〜/～` 表示 calling surface/prosody，target 不得作全書 identity 硬推。
- **False-positive 邊界**：不得把 lexical small kana `ゃゅょ` 當 expressive prosody；不得因片假名長音或一般假名詞幹誤傷 `コーヒー`、`エレベーター`、`おっぱい`、`こっそり`、`おちゃ`、`じゃんけん`。

### 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| `target="大胸（乳首）"` + term consistency | 清空 consistency；加 `glossary_target_guard.status="polluted"` |
| PERSON `target="波多江（敘事者，第一人称「我」）"` | 清空 consistency；加 guard |
| alias 含 `波多江くぅん` / `莉々子ッ` | 清空 consistency；加 guard |
| clean target `全裸生活` | consistency 正常生成 |
| lexical source `コーヒー/エレベーター/おっぱい/こっそり/おちゃ/じゃんけん` | status=`clean`，action=`keep` |
| non-PERSON target `說明書/註釋` | status=`clean`，action=`keep` |

### 5. Good / Base / Bad Cases

- Good：`おっぱい -> 大胸（乳首）` 的 terminology issue 被 guard 降權，不進 conflict group。
- Base：普通 term `全裸生活 -> 全裸生活` 仍可走 term consistency。
- Bad：把 `ちゃん` 內部 `ゃ` 或 `おちゃ` 的 `ゃ` 當 expressive marker；把 `說明書` 因「說明」二字降權。

### 6. Tests Required

- `tests/test_review_agent.py::TestGlossaryTargetGuard`：括號污染、角色說明污染、clean term、prosody alias、katakana/kana-stem/lexical-small-kana false-positive 邊界、片假名 `ッ`。
- 驗證命令：`uv run pytest tests/test_review_agent.py`。

### 7. Wrong vs Correct

#### Wrong

```python
_PROSODY_SOUND_RE = re.compile(r"[ぁぃぅぇぉゃゅょ]")  # ゃゅょ 會誤傷 lexical small kana
if re.search(r"說明|注釋", term.target): ...          # 所有 type 都誤判角色說明污染
```

#### Correct

```python
_PROSODY_SOUND_RE = re.compile(r"([ぁ-ん]ー|[ぁぃぅぇぉ]|[っッ]$|〜|～)")
if term.type == "PERSON" and _ROLE_DESCRIPTION_RE.search(term.target): ...
```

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

## Gotcha: glossary chapter 級 vs chunk 級（2026-10-25 定案：改回 chunk 級）

> **LEGACY（原敘述，保留作決策軌跡）**：legacy `_review_chapter`（orchestrator.py:370）在章級基礎上
> **再**做 chunk 級裁剪 `terms_in(terms, chunk源文)`；service `review_chapter` 直接用章級 `term_snapshot`
> （review_workflow.py:1553）。差異：每 chunk 注入的是整章詞表（非僅命中該 chunk 的子集）。
> 對詞條多的章是 token 略增，但**有界於章、非全書**（state 實證：ch20 只傳 4 條），且更貼
> `glossary_scope=chapter` 配置語意。勿以「全量注入」誤報——全書詞表只在
> `glossary_scope != "chapter"` 時才進 prompt。
>
> **DEPRECATED BY 2026-10-25 `review-budget-glossary-bloat`**：「token 略增」的前提被實測否證，
> 且該偏離同時違反 `glossary-guidelines.md` §10.1「reviewer：chunk 級」既有契約。

**否證證據（本書 `onethree-那些年，属于我的校园女神（改写）`，state 實測）**：
章級快照 ch2 = 1,117 條 / 130,022 chars ≈ 92.9k est，ch7 = 204,527 chars ≈ 146k est
——單章詞表本身就大於 `ledger=100,000`，`reviewer_system` + regional `review` stage block
（45,668 chars）+ 書級 81 名角色語用檔（15,663 chars）再疊上去，首塊 est = 148,690
（實跑 `request budget` 錯誤 `est_input=148025`）；全書 37 章僅 ch0/ch1 過帳。
維持章級注入時，render-aware 折半後仍有 12,314 個**單段塊**超帳 → 數學上不可能。

**現行契約**：章級 `terms_in` 只當候選池，`review_chapter` 逐 chunk 以
`GlossaryStore.terms_in(候選池, 塊源文)` 注入命中子集（與 translator/polisher 同口徑），
並按 `input_budget_for(ledger, CLAMP_FLOOR)` 對渲染後 prompt 折半。
事件：`review_budget_split` / `review_chunk_budget`（每塊 `est_tokens`/`budget_tokens`/`terms`）/
`review_budget_impossible`；`review_chunk_split` 仍專指 JSON 畸形拆半，勿混用。

## Scenario: 跨章一致性 QA 的 re-entry 閘（2026-10-25）

### 1. Scope / Trigger
- 觸發：改動 `ReviewService.run_consistency_qa`、`ConsistencyChecker` 的輸入面、
  `qa/` 執行記錄格式、或「這次要不要跑 QA」的判定時，必讀本節。
- 屬跨層契約（agents ↔ pipeline ↔ 檔案持久化），且與 Review 的**只讀契約**相交。

### 2. Signatures
```python
# agents/consistency.py
ConsistencyChecker._chapter_blocks(store, max_chars_each=600)
    -> list[tuple[int, str, str]]           # (章號, 章節標籤, 摘要片段)  唯一來源
ConsistencyChecker._chapter_digest_blocks(store, max_chars_each=600)
    -> list[tuple[str, str]]                # 二元視圖，供分塊渲染層
ConsistencyChecker.qa_block_digest(label: str, snippet: str) -> str   # md5 hex32
ConsistencyChecker.chapter_qa_digests(store) -> dict[int, str]
ConsistencyChecker.system_digest() -> str   # consistency_system 渲染後 sha256 hex64

# review/qa_store.py
QaRunStore(book_run_dir, *, now=None)       # 目錄 qa/qa-<stamp>/
QaRunStore.finish(*, status, issues, summary, chapter_digests,
                  system_digest, ledger, glossary_fingerprint, error=None) -> dict
latest_qa_result(book_run_dir) -> dict | None   # 只回 status=="completed"

# pipeline/review_workflow.py
ReviewService.run_consistency_qa(store) -> list[dict]      # 簽名不變
```
CLI 無新增旗標：既有的 `qa` 命令與 `translate --qa/--no-qa` 即入口。

### 3. Contracts
- **章級工作偵測**：`qa_block_digest(label, snippet)`，`snippet` = 該章首 3 + 末 2 段
  `target`、`"……".join` 後截 600 字；空摘要章不入表。
- **書級指紋三項**：`system_digest`（prompt 模板）、`ledger`（`config.llm.max_tokens`）、
  `glossary_fingerprint`（`(source,target,type)` 排序後 sha256，與 Review 共用
  `_review_glossary_fingerprint`）。
- **跳過條件**：`latest_qa_result` 存在、`status=="completed"`、三書級指紋全同、
  `chapter_digests` 與當前逐章摘要**完全相等**（含 key 集合）。→ 0 請求。
- **跳過必須回傳上次 `issues`**：`qa_issues` 會進 `report["consistency_issues"]`，
  只跳過不回傳等於「問題消失」的假陰性。
- **落盤**：`qa/qa-<stamp>/result.json` 含 `qa_id / status / started_at / finished_at /
  chapter_digests{str(ci): digest} / system_digest / ledger / glossary_fingerprint /
  summary / issues`；`usage.json` 記本次增量；`events.jsonl` 記 `qa_finished`。
- **事件**：`consistency_qa_skipped {qa_id, reason:"qa_inputs_unchanged", count, chapters}`。
- **`qa_digest` 存放位置**：QA 執行記錄，**不在** `chapters/*.json`（見 §4 硬邊界）。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| 無 `qa/` 目錄或無 completed 記錄 | 重跑 |
| 最新記錄 `status="failed"` | 視為無記錄 → 重跑（`latest_qa_result` 略過） |
| 任一書級指紋不同 | 重跑 |
| `chapter_digests` 任一 key/值不同 | 重跑 |
| 全部相同 | 0 請求 + 回傳上次 issues + 記 `consistency_qa_skipped` |
| `checker.check` 拋錯 | 寫 `status="failed"` 記錄後 re-raise；外層記 `consistency_qa_error` 並回 `[]`（exit 0 契約不變） |
| **章級摘要寫進 `chapters/*.json`** | **禁止**：擊穿 Review 只讀契約，被 `test_review_never_modifies_body_or_translation_state` 以章檔位元組比對擋下（本設計第一版即因此改掉） |
| `blocks` 為空（無 DONE 章或全空摘要） | `check` 回 `[]`；`chapter_digests` 為空 → `_qa_reusable` 直接 False（不誤判為可跳過） |

### 5. Good/Base/Bad Cases
- **Good**：翻完 → `qa` 跑一次（N 請求）→ 不改任何內容再跑 `qa` → 0 請求、
  回傳同一份 issues、事件 `consistency_qa_skipped`。
- **Base**：首次跑無記錄 → 正常掃描 → 寫 `qa/qa-<stamp>/`。
- **Bad（實測）**：改正文後仍要重跑（摘要變）；只改術語表同樣重跑（指紋變）。
- **Bad（禁止）**：把 `chapter_digests` 寫進 `chapter.meta`。第一版如此實作，
  `test_review_never_modifies_body_or_translation_state` 立即 fail
  （`chapters/ch0.json` 位元組出現 `"qa_digest"`）。

### 6. Tests Required
`tests/test_qa_reentry.py`（4 支，全部以 `replay_cache: false` 關掉請求去重才數得準）：
- `test_qa_reentry_skips_unchanged_inputs`：斷言點 = 第二次呼叫後 QA handler 命中數
  仍為 1、回傳 issues 與第一次相同、事件含 `consistency_qa_skipped`。
- `test_qa_reentry_invalidated_by_body_change`：改 `target` → 命中數 2。
- `test_qa_reentry_invalidated_by_glossary_change`：`upsert_term(..., manual=True)` → 命中數 2。
- `test_failed_or_running_record_is_never_reused`：`status="failed"` 記錄使
  `latest_qa_result` 回 `None`；`completed` 記錄可取回 issues。
- **RED 要求**：關掉閘門（`if False and self._qa_reusable(...)`）→ 首支測試 FAIL
  （`2 != 1`）。已驗證。

### 7. Wrong vs Correct
#### Wrong
```python
# 每次呼叫都全書重掃；相同輸入重跑 N 次 = N 倍 cheap-tier 請求
qa_issues = checker.check(store, glossary)
store.log_event("consistency_qa_finished", count=len(qa_issues))
return qa_issues

# 或：把工作偵測寫進章檔（擊穿 Review 只讀契約）
chapter.meta["qa_digest"] = digest
store.save_chapter(chapter)
```

#### Correct
```python
digests = checker.chapter_qa_digests(store)
latest = latest_qa_result(store.run_dir)
if self._qa_reusable(latest, digests, checker.system_digest(), ledger, glossary_fp):
    store.log_event("consistency_qa_skipped", reason="qa_inputs_unchanged", ...)
    return list(latest.get("issues") or [])      # 必須回傳，不是空表
run = QaRunStore(store.run_dir)
qa_issues = checker.check(store, glossary)
run.finish(status="completed", issues=qa_issues, summary={...},
           chapter_digests=digests, system_digest=..., ledger=..., glossary_fingerprint=...)
```

## Gotcha: 已完成 Review 刻意不跳過（2026-10-25 覆核）

> **Warning**: `ReviewService.run_session` 只對**未完成**的 Review 續跑
> （`ReviewRunStore.find_resumable` 比對 `subject_content_digest` + 配置快照 +
> `glossary_fingerprint`）；**已完成**的 Review 一律新開一輪目錄，不復用。

**這不是缺陷，是被測試鎖住的行為**：
`tests/test_orchestrator.py::TestReviewReporting::test_review_always_reruns_and_creates_a_new_review_directory`
斷言第二次 `run_review` 的審校請求數 = 第一次 × 2。

**陷阱（已踩）**：`review_workflow.py` 內有兩個**死碼**看似就是為「跳過已完成 Review」準備的：

- `ReviewService._review_skip_eligible(store, latest, terms)` — 比對 `rounds/metadata.json`
  的 `config` 與 `glossary_fingerprint`
- `ReviewService._review_usage_from_dir(store, review_id)` — 讀既有目錄的 `usage.json`

全倉**無呼叫者**。2026-10-25 我把它接進 `run_session`（外加
`latest_review_covering` + `content_digests.subject` 比對）→ 上述測試立刻 FAIL
（`4 != 8`），已 revert。

**若日後要啟用**：先決定「review 是否仍須每次獨立」這個產品語義，同步改測試與
`run_session` docstring 的「每次調用都是一輪獨立 Review」契約；不要單方面接線。
與 §QA re-entry 的差別：QA 是**確定性掃描**（同輸入必同輸出），Review 是**品質閘**
（每次都要重新挑錯），兩者不該共用同一套跳過語義。

## Scenario: 審校／潤色 prompt 的請求預算契約（2026-10-25 `review-budget-glossary-bloat`）

### 1. Scope / Trigger
- 觸發：改動 `Reviewer` / `Polisher` 的 prompt 組裝、`review_chapter` 的切塊、
  術語/角色注入範圍，或新增任何「送進 LLM 前的估算」時，必讀本節。
- 屬跨層契約（agents ↔ pipeline ↔ `llm/budget.py`），事故型態＝估算與實送不同步，
  fail-loud 發生在 `LLMClient.complete`，整輪 Review abort、無輸出。

### 2. Signatures
```python
# agents/reviewer.py ——估算與實送共用同一份渲染（唯一入口）
Reviewer.build_messages(sources, targets, glossary_terms=None,
                        characters=None, speakers=None, statuses=None) -> list[dict]
# agents/polisher.py ——同上
Polisher.build_messages(mode, targets, sources, glossary_terms, style,
                        corrective=None, characters=None,
                        speakers=None, statuses=None) -> list[dict]
# llm/budget.py
input_budget_for(ledger: int, output_need: int) -> int          # ledger − output_need
split_batch_by_budget(batch, render_batch, budget_tokens, *, item_label) -> list[list]
# pipeline/review_workflow.py
ReviewService.review_chapter(text_segs, terms, *, chapter_index, evidence, debug,
                             target_overrides, review_round,
                             on_chunk_finished, characters) -> list[dict]
```

### 3. Contracts
- `ledger = cfg.llm.max_tokens`（單請求 input+output 總帳）；可用輸入 = `ledger − CLAMP_FLOOR`（4,096）。
- 切塊兩段：粗分 `segment.max_chars_per_batch * 3` **源文字元**（保留，小章塊數不變）→
  逐粗塊以 `split_batch_by_budget` 對**渲染後** `estimate_prompt_tokens` 折半至達標。
- 術語注入：章級 `terms_in` 只當**候選池**；實際注入 = `terms_in(候選池, 塊源文)`。
  polish 同理，粒度 = `_pack_by_budget` 子批（真實請求粒度）。
- 角色語用檔：`select_chapter_characters`（`agents/char_index.py` SSOT）章級子集；
  `characters is None` 時不觸發選角。
- 事件（全部 metadata-only）：`review_budget_split`（`before`/`after`/`blocks`）、
  `review_chunk_budget`（`chapter`/`chunk_base`/`segment_count`/`est_tokens`/`budget_tokens`/`terms`）、
  `review_budget_impossible`、`review_budget_estimator_unavailable`、`review_char_index_failed`。
  `review_chunk_split` **只**代表 JSON 畸形拆半，不得挪用。
- `ledger` 未配置 = LEGACY：粗分邊界、章級整池注入、書級角色全量 → prompt byte 等價。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| `ledger` 已配置、每塊 est ≤ budget | 正常送出；每塊記 `review_chunk_budget` |
| 粗塊超 budget、可折半 | 折半後重算渲染 → 遞迴至達標 |
| 單段仍超 budget | `ValueError("单条審校塊仍超预算…")`；記 `review_budget_impossible`；**零 LLM 呼叫** |
| reviewer 無 `build_messages`（stub） | 記 `review_budget_estimator_unavailable`，退回粗分（不折半） |
| `select_chapter_characters` 拋 `ValueError` | 記 `review_char_index_failed`，沿用書級清單（不 abort） |
| `ledger <= CLAMP_FLOOR` | `input_budget_for` 拋 `ValueError`，前置失敗 |

### 5. Good / Base / Bad Cases（本書實測）
- **Good**：ch2 5 塊 est 91,902 / 94,556 / 95,170 / 90,636 / 77,832（budget 95,904）；
  第 1 輪完成 230 段 / 49 issues / 0 conflict。
- **Base（LEGACY）**：`max_tokens` 未配置 → 塊邊界 = `pack_contiguous`，8 個預算測試中
  兩條專鎖此語義。
- **Bad**：修前 ch2 首塊 est 148,690（章級 1,117 條 + 書級 81 角色）→ 實跑
  `est_input=148025` abort，全書 35/37 章都會撞。維持章級注入時 render-aware 折半
  仍有 12,314 個單段塊超帳 → 切塊無法救，必須改注入範圍。

### 6. Tests Required
`tests/test_review_budget.py`（8 案，僅確定性邏輯）：
1. `test_ledger_filters_to_chunk_hits` — 命中在場、未命中不在場
2. `test_only_chunk_hits_injected` — LEGACY 下章級池原樣注入
3. `test_every_sent_request_fits_budget` — 每個實送 `messages` 的 est ≤ budget
4. `test_single_segment_over_budget_raises_before_any_call` — `ValueError` + 事件 + 零呼叫
5. `test_legacy_keeps_pack_contiguous_boundaries` — LEGACY 塊邊界不變
6. `test_estimate_matches_sent_messages` — `build_messages` 與估算同源
7. `test_pieces_fit_budget_and_filter_terms` / `test_legacy_single_piece_keeps_all_terms` — polish

### 7. Wrong vs Correct
#### Wrong
```python
# 估算側另寫一份渲染（模板/注入一改就漂移 → 本次事故）
system = prompts.render("reviewer_system", ...)
user = prompts.render("reviewer_user", glossary=render_glossary(章級整池), ...)
est = estimate_prompt_tokens(system, user)
text = self.client.complete([{"role": "system", "content": system}, ...])  # 與 est 不同步
```
#### Correct
```python
messages = self._runtime.reviewer.build_messages(
    srcs, tgts, GlossaryStore.terms_in(terms, "\n".join(srcs)),   # 塊級命中子集
    characters=chapter_characters, speakers=speakers, statuses=statuses,
)
# 送出的就是被 split_batch_by_budget 估算過的那份 messages
```
> **注意（2026-10-25 另一改動）**：`a4024fc` 移除了 reviewer/fixer 的 regional 注入。
> 本節量測數字（含 45,668 chars regional block ≈ 32.6k est）是**移除前**的狀態；
> 若恢復 regional 注入，預算常數須重算，勿直接沿用本文 est。

## Scenario: review-apply — Review 建議的唯一落盤入口（2026-10-26）

### 1. Scope / Trigger
- 觸發：改動 `review-apply` 命令、`ReviewApplyService` / `ApplyRunStore`、
  `parse_selection` 選號語法、或「Review 建議如何變成正文」的鏈路時必讀。
- 任務：`10-25-review-apply-command`。真書實證：131 段一次落盤、二次套用被閘拒、
  重審 ch2 原 seg12 問題不再重報。

### 2. Signatures
```python
# trans_novel/pipeline/review_apply.py（新檔；仿 polish mutation 通道）
ApplyRunStore(book_run_dir, *, now=None)      # applies/apply-<ts>/；StageRun 子類
ApplyRunStore.start(*, scope, source_review_id, change_count)
ApplyRunStore.finish(*, status, termination, summary, subject_content_digest,
                     context_content_digest, applied, error=None) -> dict
ReviewApplyService(runtime).run(input_path, *, review_id=None, chapter=None,
                                apply_all=False, select=None, progress=None,
                                select_reviews=None) -> ReviewApplyOutcome
    # select/select_reviews 為交互回呼（rows, excluded 兩參）；CLI 持 stdin/console

ReviewCandidate                      # viable 候選（review_id/scope/termination/
                                     # issue_count/change_count/result/context_digest/
                                     # status；context_digest 僅供人讀/統計，不參與判定）
_list_candidates(store) -> (viable, excluded[{name, reason}])
    # viable ⇔ changes 非空（2026-10-26 逐段闸改造：**digest 不再參與 viability**；
    # 同日 task `10-26-review-apply-any-status`：**status 亦不參與**——任何
    # running/failed 只要含 changes 就可套）；排除清單僅「沒有修改建議」一類，
    # 理由附真實狀態（completed=changes 為空 / 其餘=未跑完即中止）；
    # 排序 SSOT = RunStore._iter_review_results_newest（最新在前，菜單 [1]=最新）
_merge_results(candidates, *, chapter=None, store=None) -> dict
    # stamp 升序 newer-win（ctx 互檢已隨全書閘刪除）；(ch,idx) 同值折疊
    # folded_count、異值覆蓋 superseded_count；reasons join（result.json issues
    # 權威 ∪ rounds/*/final_issues.json 歷史輪次池——changes 引用輪次 key 而最終
    # issues[] 只留尾輪）；rows 帶 `base_target`（審校當時該段 target 舊值）
    # 取消 = 回呼回空集 → outcome(status="cancelled")，不建目錄不寫任何檔含事件

# trans_novel/pipeline/runstore.py
review_content_digest(chapters) -> str   # 原 review_workflow 私有函數搬移公開（SSOT）

# trans_novel/nlp/grep.py
parse_selection(raw) -> tuple[set[int], bool, bool, set[int]]
    # 第 4 值 = excluded 原始剔除集；`a -5` 時呼叫端以總數 N 折算
```
CLI：`trans-novel review-apply <input> [--review-id ID] [--chapter N | --chapters 2-5,7] [--all] [--salvage]`
（`--review-id` 與 `--all` 互斥；缺省＝**交互 review 菜單**，可用者全列、被剔者附
原因，`1` 單選 / `1,2` 合併 / `a` 全部合并 / `r` 取消——2026-10-26 主上裁示
「NO last review result only」，**不再默認取最新**）。

### 3. Contracts
- **只讀契約不破**（2026-10-26 主上結構走 geju/goudi 定案）：`review`/`qa` 仍零寫入
  正式章；`review_apply.py` 是 `changes[].suggested_target` 的**唯一**落盤入口，
  不 reuse、不內嵌 translate 流程。
- **座標 SSOT**：`changes[].index` = `enumerate(chapter.text_segments)` 位置；
  禁止 `segment.index` 欄位查找（空白 source 段可致兩者分歧）。
- **三道閘**（2026-10-26 起第二闸由全書 digest 改**逐段 diff**，任務
  `10-26-review-apply-segment-gate`；動機實證：apply ch2 一段即把 full-book
  review 其餘 138 段全凍結，逐章人工 apply 工作流不可用）：
  1. 來源閘（2026-10-26 task `10-26-review-apply-any-status` 改寫）— **唯一判據
     `changes` 非空，`status` 不參與**。曾有 `status=completed` 硬閘，理由是
     「running/failed 記錄殘缺」，但 Review 對 `chapters/` 只讀、`changes` 只在
     `finish` 時寫入，故未完成記錄必然零 changes → 狀態閘與「changes 為空」完全
     重複，只多印誤導的「仅 completed 可套用」。現行：非 completed 來源照列照選，
     菜單打「未完成」標記（僅提示）；剔除清單只有一種理由，並附真實狀態
     （completed → `没有修改建议（changes 为空）`；其餘 → `（状态 X，未跑完即中止）`）。
     `--all` 遇 viable 空集 → `ValueError` 列全部原因。
     實證（真書 10 筆）：4 筆 running/failed/零建議者 `changes` 皆 0，拔閘後仍
     不可套——但理由從「狀態不合格」變成「沒有建議」，不再誤導。
  2. **逐段新鮮度閘** — 每筆 change 帶 `base_target`（`_review_net_changes` 的
     `baseline`，= 審校當時該段 target）。判定序（先冪等後 base，退化記錄
     base==suggested 時歸冪等）：`current == suggested` → `skipped_idempotent`；
     `current == base_target` → 可套用；其餘 → **靜默跳過計 `stale_skipped`**
     （主上裁示；不列行、不寫入、不阻擋其他段）。
     **舊格式記錄（無 `base_target`）不整批判 stale**（2026-10-26 增補，主上
     「find a way to support old format」）：`_SnapshotChain` 掃
     `applies/*/result.json`（`finished_at` + `applied[]`），只看「晚於該 Review
     `started_at`」的 apply——無 apply 觸碰該段 → base = 現值（可套用）；有 →
     base = **最後一次**觸碰它的 apply 的 `before/ch<N>.json` 同位置值。
     **位置語義**：快照是整章 `to_dict()`（含空白源文段），取值前先按非空
     `source` 過濾，與 `text_segments` 同口徑（`applied[].index` 是該位置）。
     快照缺失／apply 記錄損壞（`touched` 不可知 → 其快照章全部不可核對）／
     Review 缺 `started_at` → 無法核對 → 計 `stale_skipped` 且訊息註明原因
     （fail-soft）。新格式走 `base_target` 快路徑，**不掃鏈**（零額外 IO）。
     已知局限：只認 apply 通道的改動；Review 後的手工改動若該段從未被 apply
     觸碰過，回推看不到（舊格式本無基線可比）。
     同一三態語義在**鎖內**以 `store.load_chapter` 重讀的正文**再核一次**
     （選號期間的人工/併發改動不得寫入；兩階段計數累加進同一組
     `skipped_idempotent` / `stale_skipped`）。
     全書 `content_digests` 續寫續存，僅供統計參考，**不再用於拒絕判定**；
     `review_content_digest` 仍是 review 管線 checkpoint SSOT，勿刪。
     **`_check_fresh`（全書/章級 digest 閘）已刪除，勿復活**——復活即整批凍結。
  3. 前置狀態閘 — 鎖內**先驗完全部將觸章的 `STATUS_DONE` 才開始寫**（半套用事故：
     迴圈中途 raise 時先前章已落盤 → 部分寫入；trellis-check 已修 + 回歸測試
     `test_untranslated_chapter_blocks_all_writes`）。
- **搶救通道 salvage（2026-10-26 task `10-26-review-apply-salvage`）**：中斷的
  Review（running/failed）永遠拿不到 `changes[]`——`ReviewRunStore` 只在 `finish`
  寫入，而 `changes` 由 fix 階段的 patch 產生；但 chunks 裡已有帶**完整段落改寫
  文本**的 issues（真書實測：failed `155503` 44 條、running `162652` 5 條 /
  `083711` 2 條）。`review_salvage.py`（純讀、零 LLM）把它們升格成 change 行：
  - 來源優先序：`rounds/final/initial_issues.json`（仲裁後聚合）→ `chunks/*.json`；
    剔除集 = `rounds/final/dismissed_issues.json` ∪ chunk 內 `dismissed`
    （依 `candidate_id`，或 `(chapter,index,detail)`）——**仲裁駁回不得復活**。
  - **索引語義（實測校正，勿搞錯）**：chunk 內 `issues`（後處理、帶
    `candidate_id`）已是**全章絕對位置**；`initial_issues`（模型原吐）是
    **chunk 內相對位置**，須加檔名 `r<輪>-ch<章>-base<起點>-n<段數>` 的
    `base`。缺 `chapter` 時由檔名補；顯式 `null` 不猜（計 `invalid`）。
  - **建議形態守門（2026-10-26 事故後收緊，勿放寬）**：`suggestion` 有三種形態，
    `resolve_suggestion` 必須分類——① **整段改寫**（多數）直接收；② **差量式**
    `舊片段 → 新片段`：只在左側於**當前譯文恰出現一次**時做 `replace`，否則放棄；
    ③ **改寫指令**（`改為「…」` / `將「A」改為「B」` / `（見上条合并修改）`）
    直接放棄。另有片段守門：長度落在當前譯文 0.4–2.5 倍之外視為 snippet。
    被擋者計 `instructional`（不靜默）。**事故**：真書首跑把 17/33 條指令當譯文
    寫進正文（`滑潤度依然极好 → 滑潤度依然極好` 等），靠 `before/` 快照全數回滾。
  - 同 `(chapter,index)` 不同建議 → 留 `review_round` 較大者，計
    `salvage_conflict_count`（形態守門在衝突判定**之前**執行）。
  - 落盤契約不變：`base_target=None`（走 `_SnapshotChain`）、同走三態閘、
    `applied[].review_result == "salvaged"`（可追溯：不是 fix patch）。
  - **顯式 opt-in**：交互來源菜單列搶救來源（尾標 `[可抢救 N 条]`，選號即同意）；
    `--all` 需 `--salvage`（否則 `summary.salvage_skipped` 計數 + CLI 提示
    「另跳过 M 个可抢救来源」）；`--review-id` 零 changes 但有殘料 → 未帶旗標即
    `ValueError` 並提示條數。成功文案附「含抢救建议 N 条（未经 fix 阶段）」。
  - 已知局限（同舊格式）：Review 後的**純人工**改動若無 apply 痕跡，快照鏈回推
    看不到 → 仍判可套（`design.md` §8 已接受）。
- **mutation 面**：只改 `segment.target`；`polished`/`source`/段拓撲不動；有變章
  才寫 `applies/apply-<ts>/before|after/ch<N>.json` 快照（before=回滾源）；
  `suggested==現值` 跳過計數 `skipped_idempotent`（選單預先剔除冪等行）。
- **result.json 契約**：`applied[] = {chapter, index, review_result, issue_key_count}`
  ——**不複製 `suggested_target`**（SSOT 留 `reviews/<id>/result.json`）。
  `usage.json = {"totals": {}}`（零 LLM，不走 `flush_usage`）；事件
  `review_apply_started/finished` 雙寫（run store + 本書 events.jsonl）。
- **交互選號（主上 2026-10-25 裁示，仿 `nlp fix`）**：`1,2 3-5 -11 / a / r / 回車`；
  `parse_selection` 回傳擴 4-tuple（3 個消費端同步）；選號不得越界。交互發生在
  apply 目錄創建之前（拒絕/EOF 不留 running 殘檔）；但**全拒/零套用仍落
  `status=succeeded` 的空記錄**（契約：零寫入≠零記錄）。
- 錯誤記錄走 `errors.error_record` SSOT（code 白名單），不得手拼 code。
- **多源合併（2026-10-26 定案）**：多選/`a`/`--all` 時逐 viable 源 `changes` 求並；
  同 `(chapter,index)` suggested 相同 → 折疊計 `folded_count`，不同 → **較新 review
  覆蓋**（stamp 升序遍歷）計 `superseded_count`。**章範圍過濾（2026-10-26 task
  `10-26-review-apply-chapter-ranges`）**：`--chapter N` 單章、`--chapters 2-5,7`
  多章（0 起、含頭含尾、兩者互斥）；語法非法／空字串 → CLI `Exit 1` 零寫入；
  `scope` 落盤 `{"chapter": int|null, "chapters": [int]|null}`（單章時兩者皆填，
  舊讀者不受影響）。**覆蓋檢查**：請求的每個章都要有選中源覆蓋
  （`scope_chapter in (None, ci)`），未覆蓋章**一次全列**
  `ValueError`「审校范围不含第 3、7 章」，與 changes 是否為空無關（用法錯即拒）。
  summary 增
  `source_reviews / superseded_count / folded_count / excluded_reviews /
  stale_skipped / stale_superseded`；`source_review_id` 頂層 = 選中最新者
  （單源=唯一）。**跨批取代註記（2026-10-26 task
  `10-26-review-apply-stale-note`）**：過期段若現值命中**別源** viable 建議
  （且非自身建議）→ 另計 `stale_superseded`，尾訊息拆成
  「过期跳过 N 段（其中 M 段已被较新建议取代）」——純訊息/計數，寫入決策不變。
  （2026-10-26 前 ctx 互檢時代的真書停止規則演練：衝突率 0%——僅存歷史；
  逐段閘後合併不再看 digest。）
- **rows 顯示（R5-R6）**：row 增 `source`（`Segment.eff` 全文）、
  `reasons[]`（≤3 + `reason_total`；join 被選源 issues by `issue_key`，缺鍵安靜
  跳過）、`source_ids`（新→舊）。CLI 行 = head `來自 review-<id>`（type×N）+
  `原文 / 舊譯 / 新譯` 全文 + `理由：detail；建議：suggestion`；**全部經 Rich
  `Text` 物件**（P2-9 防注入）。成功輸出**必**明示「已写回 chapters/（章列表）
  共 N 段」`（`stale_skipped > 0` 時追加「，过期跳过 N 段」，
  其中被別源建議取代者再拆「（其中 M 段已被较新建议取代）」；=0 時不顯示）；
  快照目錄行標注「回滚快照，非数据主源」，assemble 提示明示對象是
  `output/` 產物（2026-10-26 實證：模糊文案曾令主上誤判 chapters 未寫回）。
- **理由池 Gotcha**：`changes[].issue_keys` 引用**任意輪次**的 issue，result.json
  `issues[]` 只留尾輪存活項 → pool = result.json issues ∪
  `rounds/*/final_issues.json`（目錄名升序、缺檔/壞 JSON 靜默跳過、同鍵
  result.json 權威覆蓋；輪次 IO 只對被選 viable 源觸發）。

### 4. Validation & Error Matrix
| 情形 | 行為 |
|---|---|
| running/failed review 被指定（含 `changes`） | ~~`ValueError`~~ **SUPERSEDED（2026-10-26 status-agnostic）**：照常可套 |
| 指定 review 無 `changes` | `ValueError`（理由附真實 status），Exit 1，不建 apply 目錄 |
| 指定 review 無 `changes` 但有殘料且未帶 `--salvage` | `ValueError` 明示可搶救條數與旗標，零寫入 |
| `--all` 遇僅剩搶救來源 | 略過並計 `salvage_skipped`（加 `--salvage` 才納入），CLI 提示 |
| `--chapter` 與 review scope 衝突 | `ValueError`，早退 |
| `--chapter` 與 `--chapters` 同時給 | CLI `Exit 1`（互斥），零寫入 |
| `--chapters` 語法非法／空（`5-2`/`a-3`/`""`） | CLI `Exit 1`（訊息含原文與原因） |
| 請求章未被任何選中源覆蓋 | `ValueError` 一次列出全部未覆蓋章，零寫入 |
| 新鮮度不符（逐段 stale） | 靜默跳過計數，不整批拒 |
| 選中集合併+篩後 pending 為空 | `ValueError`（列三態計數），不建目錄 |
| 將觸章非 `STATUS_DONE` | 鎖內前置 raise（零寫入）+ failed 記錄 + error 落盤 |
| 座標越界 / 章不存在 | `ValueError`「請重跑 review」 |
| 選號越界 | 忽略並提示（與 nlp fix 同語義） |
| 來源菜單 `r` / 回車 | 取消：`status=cancelled` outcome，**不建目錄、不寫事件**，Exit 0 |
| `--review-id` 與 `--all` 同用 | `ValueError` 互斥，Exit 1，service 未構建 |
| 記錄無 `base_target`（舊格式） | ~~逐段視作 stale~~ **SUPERSEDED（2026-10-26 快照鏈回推）**：見上「逐段新鮮度閘」舊格式段 |
| 舊格式 + 快照缺失／apply 記錄損壞／Review 缺 `started_at` | 無法核對 → 計 `stale_skipped`；pending 空時訊息註明原因（「快照鏈無法核對：…」） |
| 選中集 ctx digest 互不一致 | ~~`ValueError` 整批拒~~ **DEPRECATED（逐段閘接管，2026-10-26）**：合併不再看 digest |
| `--all` 且 viable 空集 | `ValueError` 列全部排除原因（fail-loud） |

### 5. Tests Required
- `tests/test_review_apply.py`（64 tests）：三閘（逐段新鮮度）、冪等、座標、
  選號折算、before/after 快照、零套用空記錄、`parse_selection` 除法、錯誤落盤 +
  error_record 白名單；**逐段閘**：AC1 凍結殺除（apply ch2 後同 review ch3
  仍 pending）、AC2 三態+鎖內复核、AC4 空集三態計數訊息；
  **舊格式快照鏈（`TestLegacySnapshotChain`，9 支）**：無 post-review apply →
  可套用、回退到 apply 的 before 值 → 仍 pending、被觸碰且已變 → stale、
  別的章被動 → 該行 pending、多源各按自身 `started_at` 判時序、
  before 快照缺失 → stale+原因、apply 記錄損壞 →
  該章 stale+原因、Review 缺 `started_at` → stale+原因、新格式不建
  `_SnapshotChain`（patch 斷言）、before 快照按 `text_segments` 位置取值
  （空白源文段位移）；**來源層**：viable/排除清單、菜單多選合併、newer-win
  `superseded_count`、同值 折疊、r 取消零目錄零事件、
  `--review-id`/`--all` 互斥、rows 四要素（原文/舊譯/新譯/理由）、
  輪次池 fallback（`test_reasons_fall_back_to_round_final_issues`、
  `test_result_json_issues_stay_authoritative_over_rounds`、
  `test_missing_or_corrupt_round_issues_are_skipped_silently`）；
  **status-agnostic 來源閘**：running+changes 可套、failed+changes 可套、
  running/failed 零建議 → 理由附狀態（`test_running_review_without_changes_is_
  excluded_by_changes_gate`）、菜單「未完成」標記（`test_cli_review_menu_marks_
  incomplete_sources`）；**跨批取代註記**：
  `test_stale_row_superseded_by_newer_source_is_counted`、
  `test_all_stale_superseded_message_breaks_down_count`、
  `test_cli_stale_note_breaks_down_superseded_count`、
  `test_cli_stale_note_omits_superseded_when_none`。
- `tests/test_review_salvage.py`（13 tests）：來源優先序（rounds/final 勝 chunks）、
  chunk 相對索引 + `base` 換算、`issues` 絕對位置不重複加 base、dismissed
  （candidate_id / 位置+detail）不復活、同位置衝突取高輪次、畸形條目計 invalid、
  壞檔/非 list fail-soft、缺 candidate_id 的合成理由鍵。
- `tests/test_review_apply.py::TestReviewApplySalvage`（7 tests）：`--review-id` 未帶
  `--salvage` 報錯、搶救落盤 + `applied[].review_result`、`--all` 跳過計數、
  三態閘仍生效、dismissed 不落盤、`_list_candidates` 三類分流、`--chapter` 過濾。
- `TestParseChapterRanges`（4 tests）+ `TestReviewApplyChapterRanges`（5 tests）：
  語法（單章/範圍/混合/尾逗號/0 起/非法 8 型）、多章只寫選中章（其他章 byte 不變）、
  單章 `scope` 兩欄皆填、`chapter`×`chapters` 互斥、未覆蓋章一次列全、全書 scope 為 null；
  CLI 3 支（解析傳參、互斥 Exit 1、非法語法 Exit 1）。
- `tests/test_glossary_review_loop.py`：既有 `parse_selection` 4-tuple 解包。
- `tests/test_architecture_boundaries.py` 不受影響（service 在 pipeline/，
  polish 先例）。

### 6. Wrong vs Correct
#### Wrong
```python
for ci in sorted(by_chapter):
    if statuses[ci] != STATUS_DONE: raise ...   # 前面章已 save → 半套用
    ...
code = getattr(error, "reason", None) or type(error).__name__   # 繞過 whitelist
if change["base_target"] is None: stale_skipped += 1            # 舊格式整批作廢
pool = _public_issues(result)   # 只用 result.json issues → changes 引用輪次
                                # key 落空，理由行整排消失（真書 ch2 seg63 實證）
if result["status"] != "completed": raise ...   # 與「changes 為空」重複的閘：
                                               # 未完成記錄的 changes 恆為空
```
#### Correct
```python
blocked = [ci for ci in sorted(by_chapter) if statuses.get(ci) != STATUS_DONE]
if blocked: raise ValueError(... 零写入 ...)
record = error_record(error)
pool = _round_issues(review_dir)                      # 歷史輪次池
pool.update(_public_issues(result["issues"]))          # result.json 權威覆蓋
cur == suggested_target: skip_idempotent             # 先冪等（退化記錄歸冪等）
elif base is None: base = _SnapshotChain(...).resolve(...)   # 舊格式：快照鏈回推
elif cur == change["base_target"]: apply             # 逐段 diff（非全書 digest）
else: stale_skipped += 1                             # 靜默跳過不阻擋其他段
    if any(other.src != self.src and other.suggested == cur
           for other in viable): stale_superseded += 1  # 僅訊息拆分，不改寫入
if not changes: excluded.append((name, "没有修改建议（状态 X…）"))  # status 只進文案
```
