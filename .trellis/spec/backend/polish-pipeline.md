# Polish Pipeline — polished 段級旗標與譯後獨立潤色遍

> 2026-08-25 定型（任務 `08-25-polish-defer-keep-translation`）。翻譯/潤色徹底解耦：
> polish 失敗永不丟譯文。實證起點：批內內聯潤色在落盤前拋出 → 整批譯文蒸發
> （舊 `orchestrator.py` `_process_batch` 缺陷）。

---

## 1. Scope / Trigger

- 觸發：改動 translate→polish 資料流、Segment 序列化欄位、章末後處理順序、
  `run_polish` 命令語義時，必讀本契約。
- 屬跨層契約（data model ↔ orchestrator ↔ CLI ↔ chapters/*.json 持久化）。

## 2. Signatures

```python
# ingest/models.py — Segment 新增欄位
polished: bool | None = None   # None=遺留段(視為已潤色) / False=待潤 / True=已潤

# ingest/models.py — polished 的 SSOT 判定（唯一一處）
Chapter.unpolished_segments: list[Segment]   # 過濾 text_segments 中 polished is False

# pipeline/polish.py（2026-08-30 B2 起為唯一入口）
class PolishService:
    def run(input_path, *, chapter, mode="polish", full=False, progress=None)
        -> PolishOutcome   # PolishOutcome(run_dir, result, usage)，pipeline/polish_run.py

# pipeline/translation.py — 狀態驅動重入（2026-10-25）
TranslationService.repolish_unpolished_chapters(
    store, glossary, style, characters=None, *, progress=None
) -> None   # 對 done 但仍含未潤色段的章補跑 run_chapter_polish_pass

# pipeline/orchestrator.py（legacy，已 DEPRECATED，待 unify 刪除）
def _process_batch(...) -> _BatchResult        # 純翻譯，無 polisher 呼叫
def _run_chapter_polish_pass(ci, store, chapter, text_segs, term_snapshot, style)
def run_polish(input_path, *, chapter, mode="polish", full: bool = False, ...)  # DEPRECATED
```

CLI：`trans-novel polish --chapter N [--mode MODE] [--full]`（2026-08-30 起直呼 `PolishService`，
不再經 `Orchestrator.run_polish`；`run_polish` 標 `DEPRECATED` 保留至 unify 刪類）。

## 3. Contracts

| 欄位/事件 | 契約 |
|---|---|
| `Segment.polished` | 翻譯寫 target 時置 `False`；潤色成功置 `True`；`to_dict/from_dict` 序列化進 `chapters/<chN>.json` |
| `None` 語義 | 舊資料缺欄位 → 遺留已潤色段，潤色遍跳過（**不回填、不全書重潤**） |
| `polished` 判定 SSOT | 只有 `Chapter.unpolished_segments` 一處定義「待潤色段」；章末潤色遍、translate 狀態重入、`PolishService.run` 子集三處共用 |
| `pipeline.polish` | ① 控制章末潤色遍是否執行；② 控制 translate 結束時是否對已 done 章做潤色狀態重入（2026-10-25）。**不影響翻譯批次流程** |
| 潤色狀態重入 | 章一旦 `done` 就不再進 `translate_chapter`（`targets = pending_chapters()`），其 `polished=False` 段失去唯一入口。故 `pipeline.polish=True` 的全書 `translate` 在章迴圈後掃 `done × unpolished_segments` 補跑。已全潤色的書 0 次 LLM。`only_chapter` 路徑不掃（該章由 `translate_chapter` 自行潤色） |
| 章末順序 | 批次翻譯 → 標點規範化 → **潤色遍** → 同步 `context.recent_targets` 與 `translation_history` → 全章術語抽取 |
| `polish_deferred` 事件 | 子批失敗時寫入 events.jsonl：`reason/chapter/start_index/count`；該子批保持 `False`，其餘子批繼續 |
| `run_polish` 三態 | 章內有 `False` 段 → 只補這些段；無 → 全章現行行為；`--full` → 強制全章 |
| 快照/原子寫 | `run_polish` 沿用 PolishRunStore before/after 快照 + 校驗全過才覆寫 |
| 術語與請求預算（2026-10-25） | `Polisher.rewrite` 收到的 `glossary_terms` 是**章級候選池**：真正的請求粒度是 `_pack_by_budget` 切的子批，故逐子批以 `GlossaryStore.terms_in` 取命中子集注入；`cfg.llm.max_tokens` 已配置時再按 `input_budget_for(ledger, CLAMP_FLOOR)` 對渲染後 prompt 折半（渲染與實送共用 `Polisher.build_messages`）。`ledger` 未配置 = LEGACY，單一子批、術語不裁剪、byte 等價 |

## 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| 潤色遍子批拋 `PolisherError`/`EmptyContentError` | 記 `polish_deferred`，該子批保持 `False`，繼續其餘子批；**章仍 DONE** |
| 潤色遍全部成功 | 對應段 `True` + `save_chapter` 增量落盤 |
| 舊格式章檔載入 | 不報錯，`polished=None`，遍跳過 |
| `run_polish` 無 `False` 段且未 `--full` | 全章模式（現行語義） |
| `pipeline.polish=True` 但 `pending_chapters()` 為空（全書已 done） | **不得**是 no-op：章迴圈後的重入掃 `done × unpolished_segments`，逐章跑 `run_chapter_polish_pass` |
| 重入掃描時某章 `unpolished_segments` 為空 | 0 次 LLM、0 次 `save_chapter`（`polished` 即工作偵測，重跑冪等） |
| 重入掃描遇 `PolisherError`/`EmptyContentError` | 沿用章末遍語意：記 `polish_deferred`，該子批留 `False`，續跑其餘子批與其餘章；**不中斷 translate** |
| 重入掃描遇 `LLMError`（重試耗盡） | **向上拋** → abort translate（與章末遍同語意，未新增錯誤策略）。已知代價：全書翻譯成功後仍可能因潤色 502 中止收尾 |
| `translate --chapter N`（`only_chapter` 非 None） | 不掃全書；該章由 `translate_chapter` 自身章末遍潤色（避免單章命令隱性改動他章） |

## 5. Good/Base/Bad Cases

- **Good**：17 段批潤色失敗 → 譯文已在盤、旗標 `False`，下次 `translate`（`pipeline.polish`
  為真）的狀態重入會自動補跑，或 `polish --chapter N` 單章補跑。
- **Base**：全新翻譯 → 全部段 `False` → 章末遍一次跑完 → 全 `True`。
- **Bad**（禁止）：在 `_process_batch` 內呼叫 `polisher.rewrite()`——重現丟譯文缺陷。
- **Bad（2026-10-25 實證）**：先用 `translate --no-polish` 翻完全書，再指望
  `translate --polish` 補潤。章已 `done` → `targets` 為空 → 0 請求 → 全書
  `polished` 永久 `False`（實測 `state/全裸が合法の…` 3034 段全 `False`，
  `events.jsonl` 同秒 `translate_run_started {"chapters": []}` /
  `translate_run_finished`，`llm_request_logs` 全檔無 `Polisher` stage）。
  重入閘就是為此而加。

## 6. Tests Required

- `tests/test_orchestrator.py`：翻譯後段 `target` 非空且 `polished is False`；
  失敗子批 defer + 其餘完成 + 章 DONE + `polish_deferred` 事件存在；
  legacy 無欄位跳過；下一章 prompt 收到的是**潤色後**的前章文本（滾動上下文同步回歸）；
  `test_translate_polish_reenters_done_chapters`（先 `--no-polish` 翻完 → 再 `--polish`
  時 pending 為空仍須補潤；斷言點：`pending_chapters() == []` 且每章 `polished` 全 `True`）
  與 `test_translate_polish_reentry_is_idempotent`（已全潤色 → 0 次潤色請求；
  斷言點：handler 中潤色 prompt 命中數 == 0）。
- `tests/test_run_polish.py`：只補 `False` 段（payload 斷言）、成功清旗、
  非 pending 段不變、`--full` 全章、CLI 轉發。

> **RED 要求**：兩支重入測試都必須在「關掉重入條件」時 fail。已驗證
> （`if False and ...` → `test_translate_polish_reenters_done_chapters` FAIL，
> 報 `第 0 章 polished 應被狀態重入翻 True`）。只加綠燈測試不算證據。

## 7. Wrong vs Correct

### 7.0 潤色狀態重入（2026-10-25）

#### Wrong
```python
# 只把章末潤色遍留在 translate_chapter 內，靠 pending_chapters() 當唯一入口。
# 章一旦 DONE 就永遠不再進入 → polished=False 的段沒有入口。
targets = store.pending_chapters()          # 全書已 done 時 = []
for ci in targets:
    self.translate_chapter(...)             # 章末潤色遍不會跑
```

#### Correct
```python
# 章迴圈後補一次狀態驅動重入（與 dialog 的 meta.status 重入同構）
for ci in targets:
    self.translate_chapter(...)
if self._runtime.config.pipeline.polish and only_chapter is None:
    self.repolish_unpolished_chapters(store, glossary, style, characters, progress=progress)
```

### 7.1 潤色遍必須在落盤之後（2026-08-25 原始契約）

### Wrong

```python
# _process_batch 內：polish 在落盤前執行，拋出即丟整批譯文
targets = self.translator.translate_batch(...)
if self.config.pipeline.polish:
    targets = self.polisher.rewrite("polish", targets, ...)   # ← 拋出=譯文蒸發
```

### Correct

```python
# 翻譯只產譯文並標記；潤色是章末獨立遍，逐子批 defer-friendly
for s, t in zip(batch, res.targets):
    s.target = t
    s.polished = False
store.save_chapter(chapter)          # 譯文先落盤
# ...章末：_run_chapter_polish_pass() 逐子批，失敗僅 defer 該子批
```

## Common Mistake: 章末改寫 target 後忘記同步下游快取

**Symptom**：下一章的滾動上下文/術語歷史用的是未潤色文本。
**Fix**：潤色遍之後必須重新同步 `context.recent_targets[-retained:]` 與
`_update_translation_history`（2026-08-25 質檢捕獲，已加回歸測試）。

## 8. B2 入口遷移（2026-08-30 `08-29-merge-v04-commands`）

### 8.1 Scope / Trigger
- Trigger：改動 polish 命令入口、Polisher agent 取用、快照/回滾語義時必讀。
- 屬跨層契約變更（CLI ↔ service ↔ agents ↔ polishes/ 持久化）。

### 8.2 Signatures
```python
# trans_novel/pipeline/polish.py（新檔）
class PolishService:
    def __init__(self, runtime: PipelineRuntime):
        self._runtime = runtime
        self._preparation = PreparationService(runtime)
        self.polisher = Polisher(runtime.client, runtime.config)   # 見 8.3
    def run(self, input_path, *, chapter, mode="polish", full=False, progress=None) -> PolishOutcome
```

### 8.3 Contracts
- **Polisher 取用**：`PolishService` 複用 `self._runtime.polisher`（`pipeline/polish.py:30`；
  runtime.py:134 唯一持有 `Polisher`）。**`runtime` 是唯一 agent 持有者**（Direction B）；
  translation 章末潤色遍（translation.py:568）與 `polish` 命令共用同一實例。
- **run_dir 契約**：每次 `run` 前設 `self.polisher.run_dir = store.run_dir`（polish.py:47），
  供失敗時落盤完整輸出；設後即用，同一進程內不並發，無串擾。
- **返回契約**：`PolishOutcome(run_dir, result, usage)` 不變（cli.py:2080-2090 消費
  `result.result["summary"]` / `result.run_dir`）。
- **行為不變**：等長契約、subset/full（`polished is False` 段只補跑）、before/after
  快照（`polishes/` 回滾源）、content digests、`flush_usage(scope="polish")`。
- **DEPRECATED**：`Orchestrator.run_polish`（orchestrator.py:770）保留至 unify 刪類，
  不再有呼叫者。

### 8.4 Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| 章未 DONE | `ValueError`（與 legacy 相同） |
| mode 不在 `POLISH_MODES` | `ValueError`（`agents/polisher.py` 定義） |
| polisher.rewrite 拋錯 | 記 `polish_finished` failed + `save_usage` + `flush_usage`，再 raise（譯文已落盤，不丟） |

### 8.5 Tests Required
- `tests/test_run_polish.py`：
  - CLI 轉發測試（既有）：mock `PolishService.run`，斷言 CLI 參數透傳正確。
  - **`TestPolishServiceBehavior`（2026-08-31 新增，oracle P1-5）**：直接驅動
    `PolishService.run()` 的五類行為測試——(a) 正文寫回 + 拓撲不變、(b) before/after
    快照建立、(c) LLM 失敗不寫正文 + run 標 failed、(d) `full=True` 全量重潤、
    (e) 子集潤色只補跑未潤色段。用 `FakeClient` 模擬 LLM。

### 8.6 Wrong vs Correct
#### Wrong
```python
# 另建 Polisher 實例：違反「runtime 唯一持有 agent」（Direction B），
# 且與 translation 章末遍共用同一 agent 的契約斷裂
self.polisher = Polisher(runtime.client, runtime.config)
```
#### Correct
```python
# 複用 runtime.polisher（polish.py:30）；run_dir 每次 run 前設置，設後即用
self.polisher = self._runtime.polisher
self.polisher.run_dir = store.run_dir
```

## Scenario: 潤色請求預算與術語子集（2026-10-25 `review-budget-glossary-bloat`）

### 1. Scope / Trigger
- 觸發：改動 `Polisher` prompt 組裝、`rewrite` 的子批切法、或術語注入範圍時必讀。
- 完整預算契約見 `review-pipeline.md`「Scenario: 審校／潤色 prompt 的請求預算契約」；
  本節只記 polisher 專屬差異。

### 2. Signatures
```python
Polisher.build_messages(mode, targets, sources, glossary_terms, style,
                        corrective=None, characters=None,
                        speakers=None, statuses=None) -> list[dict]
Polisher._split_pieces_by_budget(group, mode, glossary_terms, style,
                                 characters, budget_tokens) -> list[tuple]
    # group = (targets, sources, speakers|None, statuses|None)
    # 回傳 [(targets, sources, glossary, speakers|None, statuses|None), ...]
```

### 3. Contracts
- **真實請求粒度 = `_pack_by_budget` 子批**（`max_chars_per_batch * 2 / 3` 源文字元），
  不是呼叫方傳進來的整批；預算折半與術語裁剪都必須落在這層，否則對請求無效。
- `glossary_terms` 入參語義改為**候選池**；實際注入 = `terms_in(候選池, 子批源文)`。
- `ledger` 未配置（LEGACY）→ 單一子批、術語不裁剪、prompt byte 等價。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| 子批 est ≤ budget | 直接 `_adaptive` |
| 超 budget 且可折半 | 切半重算（含術語子集重算）→ 各自 `_adaptive` |
| 單段仍超 budget | `ValueError("单条潤色批仍超预算…")` fail-loud（與 `complete` 的總帳閘一致，不靜默） |
| 折半後模型仍結構化失敗 | 既有 `polish_deferred` 路徑不變：記事件、該子批保持 `polished=False`、其餘續跑 |

### 5. Good / Base / Bad Cases（本書實測）
- **Good**：全書 653 子批，最大 est 89,000（budget 95,904），超帳 0。
- **Bad**：修前 643 個子批超帳，最大 175,923；ch2 首子批 119,061（章級整池注入）。

### 6. Tests Required
`tests/test_review_budget.py`：
- `test_pieces_fit_budget_and_filter_terms` — 每片 est ≤ budget、非命中術語不在 prompt
- `test_legacy_single_piece_keeps_all_terms` — LEGACY 單片且術語原樣
- `tests/test_polisher_modes.py` — 既有三模式等長/索引契約回歸

### 7. Wrong vs Correct
#### Wrong
```python
# 在 pipeline 層過濾/折半 —— 對真實請求無效（polisher 會再切 2/3 預算）
sub_batches = pack(unpolished, max_chars_per_batch)
polisher.rewrite("polish", targets, glossary_terms=章級整池, ...)
```
#### Correct
```python
# 在真請求邊界（rewrite → _split_pieces_by_budget）折半並取命中子集
pieces = polisher._split_pieces_by_budget(group, "polish", 章級候選池, style, chars, budget_tokens)
```

## `translate --polish-force`：全書重潤落盤清零契約（2026-10-28 `10-28-translate-polish-force`）

- **契約**：`--polish-force` 為一次性 run 行為，**不落 config 欄位**；傳導走
  keyword-only 參數 `cli → orch.run/run_steps/run_all → TranslationService.run`
  （無隱藏實例態）。清零點＝`translation.py` run 內、章迴圈與
  `repolish_unpolished_chapters` 之前（全書/單章兩 scope 匯流處）；
  `force_polish_reset` 逐章 load→`reset_polished_flags`→`save_chapter` 原子寫。
- **只動旗標**：僅 `segment.polished=False`；空 target 段跳過；`target/source/
  index/anchor/拓撲/meta/manifest 完成態/polishes 快照`一律不動——清零後
  before 快照仍是回滾源。**禁止**任何模組在此路徑順帶重翻或改譯文。
- **雙閘**：CLI 在 `config.pipeline.polish` 關閉時 fail fast；service 內再守一次
  （防「清零後無人重潤→永久待潤」狀態退化）。SRT 路徑明確拒絕本旗標。
- **冪等**：無變更時不寫盤、不記事件；`polish_force_reset` 事件僅在 flipped>0 時
  記錄（chapters/segments/only_chapter）。二次不帶旗標重跑＝既有補跑語義。
