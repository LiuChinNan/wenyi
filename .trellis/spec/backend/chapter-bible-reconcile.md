# 逐章 Bible 增量归并契约（Chapter Bible Reconcile）

> 2026-08-21 落地（task `08-21-chapter-bible-reconcile`，option C）。解决逐章
> 角色/术语证据在跨章时名字漂移、下一章 known_context 读不到规范化名字的问题。

## 1. Scope / Trigger

- 触发：prepare 逐章证据管线中，每章分析产出 `chapter_analysis`（含
  `characters`/`terms`/`style_notes`），需要**累积成 book-scope bible** 并
  回灌下一章的 `known_context`。
- 核心不变量：**bible 是 append-only 的累积真相**；既有的 bible 条目冻结，
  新/变化的 source 才触发归并；归并结果（规范化名字）通过
  `_render_accumulated` 进入下一章 `known_context`。
- **2026-08-22 進化（task `08-21-canonical-dealias-majority-vote`）**：歸併語義
  已由「per-source `merge_character_bible`（無投票）」升級為「canonical de-alias
  + MAJOR VOTING」——`merge_character_bible` 已由 `vote_merge_character` 取代；
  證據先經 canonical 映射歸一，digest 按 canonical source 計，逐 canonical 角色
  vote-merge。完整契約見 `canonical-dealias.md`。本檔 digest 門控骨架不變。

## 2. Signatures

```python
# trans_novel/pipeline/understanding.py（2026-08-30 B3 起遷移至此）
class UnderstandingService:
    def build(self, store, progress=None) -> str:   # 原 Orchestrator._build_understanding
    def _reconcile_bible(self, store, analysis: dict, book_brief: str | None)
        -> tuple[dict, int]:
        """digest 门控的归并核心。返回 (analysis[含 analysis["characters"]],
        merged_count)。shared by _finalize_bible 与 _incremental_reconcile。"""
    def _incremental_reconcile(self, store, book_brief: str | None) -> None:
        """逐章循环每章后调用：读取累积 evidence → _reconcile_bible → 写回
        bible（store 内的 book-scope 累积结构）。"""
    def _render_accumulated(self, store) -> str:
        """优先渲染归并后的 bible（analysis["characters"]），bible 为空时退化
        为 raw evidence。输出即下一章 known_context 的内容。"""

# trans_novel/pipeline/preparation.py:36-41 — understanding_fn 縫
#   PreparationService.__init__ 預設 understanding_fn = UnderstandingService(runtime).build
#   契約：`callable(store, progress=None) -> str`（回傳書梗概字串）

# trans_novel/pipeline/orchestrator.py（legacy 複製體，已 DEPRECATED，待 unify 刪除）
def _reconcile_bible(...) ...     # DEPRECATED
def _incremental_reconcile(...)   # DEPRECATED
def _render_accumulated(...)      # DEPRECATED

# trans_novel/agents/analyzer.py:312
def merge_character_bible(existing: dict, incoming: dict) -> tuple[dict, int]:
    """逐 source 归并；digest 未变的 source 跳过（幂等）；返回 (merged, n)。"""
```

## 3. Contracts

- **digest 门控**：每个 source 的 `source_digest` 未变 → 跳过归并（幂等，
  重复跑不产生重复条目）。digest 变化 → 仅该 source 触发归并。
- **append-only**：bible 已有 canonical 名字条目时，新 evidence 的同名 source
  归并进该条目；**同名但来源冲突**（不同 source 指向不同 canonical）→ 冻结
  既有条目，新 source 作为独立条目 append，不静默覆盖。
- **next-chapter feed**：`_render_accumulated` 输出进入 `known_context`
  （`_map_chapter_evidence` 中 `known_context = self._render_accumulated(store)`），
  使下一章 analyzer 读到规范化名字，抑制漂移。
- **style notes**：`_finalize_bible` 仍独占 style notes 处理；`_reconcile_bible`
  只管 characters/terms，不碰 style。

## 4. Validation & Error Matrix

| 条件 | 行为 |
|------|------|
| source_digest 未变 | 跳过该 source 归并（幂等） |
| source_digest 变化 | 仅该 source 归并，merged_count+1 |
| 同名不同源（canonical 冲突） | 冻结既有，append 新条目（不覆盖） |
| bible 为空（首章/无归并） | `_render_accumulated` 退化 raw evidence |
| merge_character_bible 抛错 | 由调用方 Agent 回退默认值，不中断管线 |

## 5. Good / Base / Bad Cases

- **Good**：第 3 章新增一个角色 → 仅该 source 归并，第 1/2 章条目不变；
  第 4 章 known_context 含全部 3 章规范化名字。
- **Base**：单章重跑（digest 不变）→ `merged_count == 0`，bible 不变。
- **Bad**：把 raw evidence 直接当 bible 回灌 → 下一章读到未归并的漂移名字
  （本契约要消除的状态）。

## 6. Tests Required

`tests/test_chapter_bible_reconcile.py`（已落地，4 用例）：
- digest 门控：仅新 source 归并，既有跳过。
- 幂等：evidence 不变重跑 → merged_count==0。
- bible 优先渲染 + raw 退化：bible 非空渲染 bible，空时退化 raw。
- 共用核心：`_finalize_bible` 与 `_incremental_reconcile` 经同一
  `_reconcile_bible` 路径。

断言点：`merged_count` 值、`analysis["characters"]` 条目数、`_render_accumulated`
输出含规范化名字。

## 7. Wrong vs Correct

#### Wrong
```python
# 每章重新从 raw evidence 拼 known_context，不累积 bible
known_context = render_raw_evidence(store)  # 漂移、无规范化
```

#### Correct
```python
# 逐章归并回 bible，下一章读归并结果
self._incremental_reconcile(store, book_brief)
known_context = self._render_accumulated(store)  # 含规范化名字
```

## Common Mistake

> **Warning**: 不要在 `_reconcile_bible` 内对描述性字段（note/age/sexual_*/style_note）
> 套长度上限——违反 LLM 输出保护原则（见 `llm-output-preservation.md`）。归并只守
> digest 门控 + append-only，不裁剪内容。

## 8. Rich 欄位結構化合成（2026-08-23 `08-23-rich-synthesis-redesign`）

### 8.1 Scope / Trigger
- Trigger：角色 rich 欄位（human/age/note/sexual_*/illustrate_reference）原為
  自由文字/巢狀 dict，無矛盾記錄、無跨章證據溯源；靜態多數會刪除少數觀測
  （如 C杯 vs F杯、男胸 vs 女胸）。改為 host 驗證的結構化物件。
- 屬 cross-layer 資料模型變更（canonical.json 內 character 條目 rich 欄位形狀），
  需 code-spec 深度。

### 8.2 Signatures
```python
# trans_novel/agents/analyzer.py
def _parse_rich_field(raw: Any, base: Any) -> Any: ...
def _validate_rich_struct(raw: dict, base: Any) -> Any: ...
def _rich_to_text(value: Any) -> str: ...

# vote_merge_character 内部 rich 合成
merged[k] = _parse_rich_field(data.get(k), base.get(k))   # k in _CHARACTER_RICH_FIELDS
# 初始 merged 已排除 rich 欄位（計票層 _is_rich_leaf 不計 rich 葉鍵）
```

### 8.3 Contracts
- **rich 欄位值形狀**（canonical character 條目）：
  ```python
  {
    "sub_attrs": {str: str},                 # 子維度鍵→值（如 hair/body）
    "conflicts": [                           # 矛盾記錄（不得靜態多數刪除）
      {"dimension": str, "values": {值: 票數}, "evidence_refs": [章序, ...]}
    ],
    "evidence_refs": [章序, ...],            # 整欄位證據溯源
  }
  ```
- **向下兼容**：舊字串（如 `"日本人"`）或舊巢狀 dict（如 `{"hair": "长发"}`）
  仍合法；`_parse_rich_field` 把舊巢狀包成 `{"sub_attrs": {...}, "conflicts": [], "evidence_refs": []}`。
- **prompt 約束**（`VOTE_MERGE_CHARACTER_SYSTEM`）：rich 欄位改結構化物件輸出；
  矛盾經 `conflicts` 記錄並附 `evidence_refs`；「章證據非獨立觀測，性別/身體/時間演變
  欄位禁用靜態多數刪除」。

### 8.4 Validation & Error Matrix
| 條件 | 行為 |
|------|------|
| LLM 回結構化物件（含 sub_attrs/conflicts/evidence_refs） | 直接採用，host 校驗形狀 |
| LLM 回舊巢狀 dict | 自動包裝為 `{"sub_attrs": {...}, "conflicts": [], "evidence_refs": []}` |
| LLM 回字串 | 原樣保留（舊格式/遷移） |
| conflicts 缺 `dimension` | 丟棄該條；全空 → 回退 base |
| sub_attrs 非 str→str | 僅保留可 `_text` 的鍵；空 → 回退 base |
| 全空/畸形 | 回退 `base`（抽樣已知值），**不寫空串覆蓋** |

### 8.5 Good / Base / Bad Cases
- **Good**：C杯(2章) vs F杯(1章) → `sub_attrs.breast="C杯"` + `conflicts=[{dimension:"breast",values:{"C杯":2,"F杯":1},evidence_refs:[1,2,3]}]`；少數保留。
- **Base**：單章重跑（rich 全空）→ `_parse_rich_field` 回退 `base`，rich 欄位不變。
- **Bad**：把 rich 當普通 leaf 計票、靜態多數刪除少數 → 矛盾消失（本契約要消除的狀態）。

### 8.6 Tests Required
- `tests/test_canonical_vote.py::TestRichFieldHelpers`：
  - `test_parse_structured_dict`：結構化物件解析、conflicts/evidence_refs 保留。
  - `test_parse_legacy_nested_wrapped`：舊巢狀自動包裝。
  - `test_parse_malformed_falls_back_to_base`：畸形/全空回退 base（非 None/空串）。
  - `test_parse_string_migration`：字串原樣保留；空串回退 base。
  - `test_rich_to_text_renders`：字串/結構化/舊巢狀/空 渲染正確。
- `tests/test_canonical_vote.py::TestVoteMergeCharacter::test_nested_leaf_vote_converges`：
  `merged["illustrate_reference"]["sub_attrs"]["hair"]=="长发"` 且 conflicts/evidence_refs 為 list。

### 8.7 Wrong vs Correct
#### Wrong
```python
# rich 當普通 leaf 計票，平票靜態多數取最多數，少數觀測被丟
merged[k] = _prefer_known(resolved_nested.get(k), merged.get(k))  # 無矛盾記錄
```
#### Correct
```python
# host 驗證結構化物件，矛盾經 conflicts 保留，畸形回退已知值
merged[k] = _parse_rich_field(data.get(k), base.get(k))
```

### 8.8 已知不一致（follow-up）
- `merge_character_bible`（orchestrator 增量路徑，非 `vote_merge_character`）仍產舊巢狀
  rich；因 `rich_bible_brief` 走 `_rich_to_text` 兼容渲染不影響輸出，但 canonical 內兩路
  格式未統一，建議後續統一為結構化物件。

## 关联

- `llm-output-preservation.md`：归并层不丢 LLM 输出。
- `glossary-guidelines.md` §7：prepare 逐章证据管线 + provenance（同源 digest 概念）。
- `flow-diagrams.md`：prepare-nlp 逐章管线上下文。

## 9. B3 遷移 + understanding_fn 縫（2026-08-30 `08-29-merge-v04-commands`）

### 9.1 Scope / Trigger
- Trigger：改動 prepare 全書理解/逐章證據管線入口、`analysis.json` 形狀時必讀。
- 屬跨層契約（PreparationService ↔ UnderstandingService ↔ agents ↔ analysis/bible 持久化）。

### 9.2 Signatures
```python
# trans_novel/pipeline/preparation.py:36-41
class PreparationService:
    def __init__(self, runtime):
        self._runtime = runtime
        self.understanding_fn = UnderstandingService(runtime).build   # 預設即新服務

# 契約：understanding_fn(store, progress=None) -> str  # 回傳書梗概（book synopsis）
# orchestrator.py __init__ 對 understanding_fn 的 lambda 注入已移除（2026-08-30）。
```

### 9.3 Contracts
- **縫契約**：`PreparationService.ensure_understanding`（preparation.py:299）呼叫
  `self.understanding_fn(store, progress=None)`；回傳值即 `run()`/`_run_locked` 的
  `book_synopsis`（傳給 TranslationService）。遷移後預設＝`UnderstandingService.build`。
- **方法所有權**（與 unify 切分）：本 task 擁有 `_build_understanding` + 22 個
  style-layer 方法（`_map_chapter_evidence`/`_accumulate_evidence`/`_reconcile_bible`/
  `_finalize_bible`/`_finalize_style`/`_build_canonical_maps`/`_reduce_terms_v2`/
  `_sync_glossary_aliases`/`purge_meta_evidence`/`_translate_titles` 等）；orchestrator
  留 DEPRECATED 複製體待 unify 刪類。
- **agent 取用**：`UnderstandingService` 一律 `self._runtime.analyzer`/`synopsizer`
  （runtime 唯一持有），不新建。

### 9.4 已知債：analysis.characters 空 `{}` 條目
- **實證**（state 真書 `analysis.json`）：34 個 characters 中 index 15–33 共 **19 個 `{}`**；
  對應 `_render_accumulated` 渲染出 455 行中 19 行 `  - ()`。
- **根因**：`UnderstandingService._reconcile_bible`（understanding.py:1035-1059）對
  canonical-only source 寫 `sampling_chars.get(src, {})`——canonical 有 34 角色、
  chapter evidence 桶只有 15 章 → 空物件是「canonical 索引 vs 章證據桶」兩層混淆產物。
- **定性**：既有債（B3 原樣複製，非本 diff 新造）。**高端清理候選**：明確三模型
  `Evidence`（逐章候選）/ `CanonicalIndex`（alias→canonical）/ `BibleEntry`（非空
  `source`）；`analysis.characters` 只存合法 `BibleEntry`，canonical-only 條目不
  materialize 成 `{}`。

### 9.5 Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| understanding_fn 為 None | 回退 preparation.py 內建輕量預掃（既有 fallback 保留至 unify） |
| 章 evidence 桶缺 canonical source | `sampling_chars.get(src, {})` → 空 `{}`（已知債，見 9.4） |
| build 拋錯 | 由呼叫方 Agent 回退預設值，不中斷 prepare（既有契約） |

### 9.6 Tests Required
- `tests/test_chapter_bible_reconcile.py` / `test_canonical_vote.py` / `test_style_vote.py` /
  `test_evidence_merge.py`：fixture 已改 `self.und`（UnderstandingService）；行為斷言不變。
- `test_architecture_boundaries` 5 個：仍紅（Orchestrator 仍暴露 legacy 方法）；
  **unify 刪類後預期翻綠**——不是本 task 回歸。

### 9.7 Wrong vs Correct
#### Wrong
```python
# 直接呼叫 orchestrator legacy 方法（已無注入路徑，且 unify 將刪）
self._preparation.understanding_fn = lambda store, p=None: self._build_understanding(store, p)
```
#### Correct
```python
# 預設即 UnderstandingService.build；orchestrator 不再注入
self._preparation.understanding_fn = UnderstandingService(runtime).build
```

## 10. wave 並行（2026-08-31 `08-31-chapter-analysis-wave-concurrency`）

### 10.1 Scope / Trigger
- Trigger：`prepare` 逐章分析（`understanding.py` `_map_chapter_evidence`）由循序改為
  wave 並行；`chapter_analysis_concurrency`（PipelineConfig，預設 4，用戶設 2）控制 wave 大小。
- 屬跨層並行契約（`config.py` 新欄位 + `understanding.py` wave 重構）。

### 10.2 契約
- **wave 切分**：`todo` 按 `chapter_analysis_concurrency` 切 wave（每 wave 最多 N 章）。
- **wave 內**：`ThreadPoolExecutor` 提交 `digest_chapter`(fast) + `analyze_chapter`(cheap)；
  `as_completed` 主線程收結果。LLM 進線程，落盤留主線程（prescan 模式，`preparation.py:373`）。
- **全回饋（wave 粒度）**：wave 起點 `known_context = _render_accumulated(store)` 快照供 wave 內
  各章共用；wave 末主線程 `_incremental_reconcile(store, book_brief)` 更新 bible，下一 wave
  的 `known_context` 讀到上一 wave 歸併結果。
- **落盤確定性**：wave 末按 **wave 章序**（非 `as_completed` 完成序）遍歷 `results[ci]`，
  使 **state 落盤 + `book_understanding_chapter_analysis_saved` 事件**按章序（確定）。
- **LLM telemetry 例外**：`LLMClient._emit_event` 由 worker 線程呼叫，`events.jsonl` 中 LLM
  telemetry（`llm_retry`/`llm_truncated` 等）保留**真實完成序**，不重排（重排會丟失真實時序且無收益）。
- **事件序（byte-identical）**：`book_understanding_chapter_analysis_saved` 事件在
  `_incremental_reconcile` **之後**記錄，與舊循序實作的事件序一致；`chapter_analysis_concurrency=1`
  時整條管線行為與舊循序 byte-identical（R4）。
- **線程安全**：LLM client 有 `threading.Lock()` 保護（`llm/base.py:26`、`llm/usage.py:155`）；
  閉包以 default-arg 綁定 `ci/src/need_digest`，`known_context`/`book_brief` 在 wave 生命週期內唯讀。

### 10.3 Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| `chapter_analysis_concurrency=1` | 每 wave 1 章，與舊循序 byte-identical（產物 + 事件序） |
| `chapter_analysis_concurrency>1` | wave 內 LLM 並行，wave 末主線程落盤 + 歸併 |
| 重跑證據不變 | digest 命中 → 零 LLM（既有 `test_stable_rerun_byte_identical_no_merge`） |
| Agent LLM 呼叫失敗 | `Agent._ask_json` 回預設值（`analyze_chapter`/`digest_chapter` 回 `{}`/`""`），不中斷管線 |
| reconcile / state 未處理失敗 | **propagate**（state integrity 失敗不靜默吞、不新增 fallback 掩蓋） |

### 10.4 Tests Required
- `tests/test_evidence_merge.py::TestChapterAnalysisWaveConcurrency`：
  - `test_wave_reconcile_propagates_feedback`（concurrency=2，4 章 → 2 wave；wave-1 `known_context`
    為「（無）」、wave-2 含 wave-1 歸併的「綾小路」；精確抽取 `known_context` 區塊避開
    `book_brief`「（無）」干擾）。
  - `test_concurrency_one_sequential_feedback`（concurrency=1，逐章循序全回饋：章 0 空回饋、
    章 1..N 各含前章歸併結果，與 wave>1 的 2+2 分佈可區分）。

### 10.5 Wrong vs Correct
#### Wrong
```python
# 按 as_completed 完成序落盤/記事件 → 跨 run 產物寫入序不確定
for fut in as_completed(futs):
    ci = futs[fut]
    store.save_chapter(loaded[ci])  # 完成序 = 非確定
```
#### Correct
```python
# wave 末按章序遍歷 + 事件在歸併後記錄（確定性 + byte-identical）
for ci, _, _ in wave:
    store.save_chapter(loaded[ci])
self._incremental_reconcile(store, book_brief)
for ci, scope in saved_scopes:
    store.log_event("book_understanding_chapter_analysis_saved", ...)
```

### 10.6 全命令並行現狀（審查結論，詳見 `research/concurrency-review.md`）
| 命令 | 並行狀態 | 位置 |
|---|---|---|
| prepare-digest | 並行（`prescan_concurrency`） | `preparation.py:373` |
| prepare-chapter_analysis | **本任務 wave 並行** | `understanding.py` `_map_chapter_evidence` |
| translate | 循序（rolling context 前向依賴） | `translation.py:162` |
| polish | 循序（章內子批） | `polish.py:32` |
| review | 並行（塊級 `review_concurrency`） | `review_workflow.py:424/666/1770` |
| annotation_aligner | 並行（`annotation_alignment_concurrency`） | `annotation_aligner.py:366` |
- translate/polish 並行化僅審查記錄，留後續獨立任務；建議抽共用 wave helper 供三命令複用。

## 11. 分析結果狀態化 + 指紋完整性（2026-08-31 `08-31-analyzer-state-recovery`）

### 11.1 Scope / Trigger
- Trigger：改動逐章分析結果的**狀態機**（`chapter_analysis_status`）、**指紋**
  （`source_window_fingerprint` / `analyzer_profile_fingerprint`）、或 **understand 命令**
  時必讀。本節記錄 check 階段實證的指紋完整性坑。

### 11.2 指紋必須含 provider 切換維度
- **坑（check 實證）**：`analyzer_profile_fingerprint` 若只 hash 頂層 `llm_cfg.model`，
  真實 `LLMConfig` 無頂層 `model`（model 在 `tiers.<tier>.model`）→ `AttributeError`
  （舊測試用 `SimpleNamespace` 掩蓋，真實 Config 必崩）。
- **修**：指紋輸入必須含：`base_url`（model identity）、`tiers.<tier>.model`、
  `tiers.<tier>.options`（thinking / reasoning_effort）、`tiers.<tier>.sampling`（溫度等
  七鍵）、`max_tokens`、prompt 版本、`source_lang`/`target_lang`。
- **Why it matters**：主上本地 `config.yaml` 會切換 `base_url`/`model`（local-qwen ↔
  Qwen3.5-27B）。指紋不含這些維度 → 切換 provider 後指紋不變 → 舊分析永不失效、
  重跑仍跳過（正是本任務要修的主病「分析失敗被當完成」的變體）。
- **規則**：寫指紋函數前先 grep 全倉確認 model/base_url 在 config 的真實位置，
  勿假設頂層有 `model`。

### 11.3 冪等契約
- 重跑時 `valid` 章且指紋未變 → **跳過（0 請求）**。原碼指紋未變時 `pass` 直接穿透，
  讓 `valid` 章落進 todo 重投 → 違反 design §2.3 步驟 2。
- `empty_confirmed` 且 `retry_empty_confirmed=False`（translate/prepare 路徑）→ 跳過（0 請求）。
- `failed` / `suspect_empty` / 無狀態舊章 / `empty_confirmed` 且 `retry_empty_confirmed=True`
  → 重投（recovery epoch，每 epoch ≤2 個 HTTP 請求）。

### 11.4 單一 retry owner
- 重投決策上提到 `UnderstandingService` 管 physical request budget；`Analyzer.analyze_chapter_once(src, window, profile)`
  只做單次呼叫、回傳 outcome（`scope`/`failure_kind`/`physical_request_count`），不吞例外。
- 避免「兩級重試」（`analyze_chapter` 內建半窗口重投 + 外層再 recover）導致一次操作 4 請求。

### 11.5 Wrong vs Correct
#### Wrong
```python
# 指紋只 hash 頂層 llm_cfg.model（LLMConfig 無此欄位 → 崩潰）+ 重跑 valid 章穿透重投
fp = _hash(llm_cfg.model)          # AttributeError on real Config
if fp == stored_fp:
    pass                            # valid 章落進 todo 重投（非 0 請求）
```
#### Correct
```python
# 指紋含 base_url + tier model/options/sampling + max_tokens + prompt 版本 + src/tgt
# 重跑 valid 且指紋未變 → 跳過（0 請求）
fp = _hash(base_url, tier_model, tier_options, tier_sampling, max_tokens, prompt_ver, src, tgt)
if fp == stored_fp and status == "valid":
    continue  # 0 請求
```

### 11.6 Tests Required
- `tests/test_analyzer_recovery.py::TestUnderstandingStateRecovery`（6 整合測試）：
  指紋確定性、`analyze_chapter_once` 成功/`EmptyContentError`/網路錯誤、
  `empty_confirmed` 重跑 0 請求、未選章 `analyze_chapter_once` 呼叫數 = 0、
  指紋失效重投、`valid` 冪等。
- `tests/test_cli.py::test_understand_command_runs_full_build_with_chapter_filter`：
  `--chapters` 解析 + `retry_empty_confirmed=True` 傳遞。
- 真實 Config 整合測試（非 SimpleNamespace）：驗證指紋在真實 `LLMConfig` 下不崩潰、
  provider 切換時指紋確實變。

### 11.7 MD5 `action_fingerprint` 必須 hash 渲染 messages（2026-08-31 tre-4 check 實證）
- **坑（tre-4 check 實證）**：`action_fingerprint` 若只 hash 靜態 prompt 模板名
  （字面量 `"analyzer_chapter_system"`/`"analyzer_chapter_user"`），prompt 模板內容變更
  不會使舊分析失效 → 指紋恆定、重跑跳過（主病變體）。
- **修**：`action_fingerprint(input_text, messages)` = `MD5(input_text + "\n" + canonical_json(messages))`
  （`json.dumps(messages, ensure_ascii=False, sort_keys=True, separators=(",", ":")`）。
  `messages` 必須是**實際送入 LLM 的完整渲染 messages**（`_fingerprint_messages()` 產生）：
  - system prompt **完整渲染**（模板實際內容 + src/tgt + NER 內聯規則），非模板名。
  - user prompt 渲染時 `book_brief`/`known_context` 置空（design §2.2：動態上下文不參與
    hash，避免前章 evidence 改動連鎖失效後章，保冪等）。
  - `input_text` = 實際送入的章原文窗口（首次 8000；retry 4000）。
- **retry 窗口**：retry 用 4000 字窗口時，`input_text` 記**實際用的窗口**（4000），
  不得把 8000 字指紋套到 4000 字結果上（ora-3 缺口 #2）。
- **事件名三分支**（tre-4 修）：重投結果 `empty_confirmed` → `analyzer_empty_confirmed`、
  `failed` → `analyzer_retry_failed`、其餘 → `analyzer_recovered`（避免 `failed` 誤記成
  `analyzer_recovered` 造成遙測失真）。
- **MD5 遷移（全倉無 SHA）**：`source_sha256`→`source_md5`、`sha256` key→`md5`、
  `content_digest`/`source_chapter_digest`/`_review_content_digest` 全改 MD5、regex `{64}`→`{32}`。
  指紋只當 cache/recompute gate（非加密），MD5 碰撞可接受。

### 11.8 Oracle 接受項修復（2026-08-31 tre-5 implement + tre-4 check 實證）
- **P0-2 指紋必含 LLM profile 維度**（ora-2 實證：切 provider/model/thinking 時指紋不變）：
  `action_fingerprint` 第三參數 `profile` 由 `_analyzer_profile(runtime)` 構建，canonical payload 必含
  `provider` / `base_url` / `tiers.<tier>.model` / `tiers.<tier>.options`（thinking/reasoning_effort）/
  `tiers.<tier>.sampling` 七鍵 / 全域 `sampling` 七鍵 / `max_tokens` / `src` / `tgt`。
  動態 `book_brief`/`known_context` 明確排除（避免 cascade 失效）。
  **規則**：切 provider/model/thinking 後指紋必須變，否則舊分析永不失效（主病變體）。
- **P0-3 舊 SHA state fail-fast**（state 語料實證：`v10_bad`/`v9_bad` manifest 有 64 位
  `source_sha256` 無 `source_md5`）：`runstore._validate_source_identity` 偵測到 manifest 有
  `source_sha256` 而無合法 `source_md5`（32 位）→ 拋 `ValueError` 要求重新初始化 state，
  不靜默當「未帶身份」接受不同輸入。無任何身份欄位的 state 仍保持原靜默跳過兼容。
- **P0-4 `all_claims_rejected` 獨立失敗原因**：`Analyzer.analyze_chapter_once` outcome 記
  `submitted_claim_count` + `accepted_claim_count`；`submitted>0` 且 `accepted==0` 且無有效
  style → `failure_kind="all_claims_rejected"` → `_classify_chapter_analysis` 映射 `failed`
  （非 `suspect_empty`）。區分「模型合法全空」（suspect_empty）與「模型回非空但全被准入閘
  拒收」（all_claims_rejected → failed）。
- **P1 `understanding_fn` 縫 2 參數**：`preparation.ensure_understanding` 在 `options is None`
  時維持 2 參數呼叫 `understanding_fn(store, progress)`；僅 `options` 非空才傳第三參數
  `UnderstandingRunOptions`。型別標註 `UnderstandingRunOptions | None`。
- **P0-1 六鍵 skip 冪等**：`options is None`（prepare/translate 路徑）對已有完整 `chapter_analysis`
  （六風格鍵齊全）直接跳過（0 請求，byte-identical）；只有 `understand` 路徑（`options` 非空、
  `retry_empty_confirmed=True`）才讀/寫 `action_fingerprint` + 重判 legacy state。
- **Tests**：`tests/test_analyzer_recovery.py`（`test_analyze_chapter_once_all_claims_rejected`、
  `test_analyze_chapter_once_submitted_accepted_counts`）+ `tests/test_usage.py`
  （`test_legacy_sha256_without_md5_is_rejected`）。全量 1374 通過 + ruff 全綠（tre-4 複核）。

## 12. digest-only 回填 + meta 章 SSOT 消費者（2026-09-02 `09-02-scope-skip-consistency`）

### 12.1 Scope / Trigger
- Trigger：改動 `_map_chapter_evidence` 冪等 skip 條件、`sample_text` 取樣過濾、
  CLI prepare 報數時必讀。本節修訂 §11.8 P0-1 的 skip 語義。

### 12.2 契約
- **skip 條件修訂（amends §11.8 P0-1）**：`chapter_analysis` 六鍵齊全**且**
  `meta["source_digest"]` 非空 → 跳過（0 請求）。六鍵齊全但 digest 空 →
  **digest-only 重入 todo**（todo tuple 4 元：`(ci, src, need_digest, digest_only)`）。
  根因：`digest_chapter` LLM 失敗回退 `""`（Agent 契約），舊 skip 只看 analysis
  → digest 失敗章永不重試、從 book_synopsis 靜默消失。
- **digest-only 章 zero-analyze**：wave `_run` 提前返回——只呼叫
  `digest_chapter`，**不**呼叫 `analyze_chapter`/`analyze_chapter_once`，
  **不**寫 `chapter_analysis_status`/`action_fingerprint`/`attempts`；scope
  復用已存 `chapter_analysis`。wave 末只寫 `source_digest`（truthy 才寫），
  不覆寫既有 `chapter_analysis`、不重存 evidence。
- **無死循環**：digest 回填再失敗 → `""` → 不寫 → 下次重跑再補。
- **`_is_meta_chapter` SSOT 消費者（3 處）**：`_map_chapter_evidence`、
  `PreparationService.sample_text`（取代舊 `len(t) > 200` 過濾——兩套閾值
  200/1000 曾並存，200–999 字偽敘事章可進風格取樣卻被章級分析排除）、
  CLI `_prepare_impl` 報數分母。全 meta 書兜底：不排除（sample）/分母回退
  全章（報數），對齊 `_all_meta` 語義。**禁止在任何消費點重複實作判定**。

### 12.3 Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| 六鍵齊 + digest 非空 | 跳過（0 請求，冪等不變） |
| 六鍵齊 + digest 空 | digest-only 回填：1 次 digest 呼叫，0 次 analyze |
| digest 回填再失敗 | 回 `""` 不寫，下次重跑再補 |
| 全書皆 meta 章 | sample_text/報數回退「不排除/全章」，不丟樣本 |

### 12.4 Tests Required
- `tests/test_scope_skip_consistency.py`（3 類 6 測試）：meta 過濾取樣、
  digest-only 回填（1 digest + 0 analyze + `chapter_analysis` 逐位元不變 +
  既有 digest 章 0 請求）、CLI 報數分母排除 meta 章含附注。

### 12.5 Wrong vs Correct
#### Wrong
```python
# 六鍵齊全即跳過——digest 失敗章永久丟失（舊行為）
if isinstance(ca, dict) and all(k in ca for k in _STYLE_KEYS):
    continue  # digest 空的章也跳過 → book_synopsis 靜默缺章
```
#### Correct
```python
# 六鍵齊 + digest 非空才跳過；digest 空重入 todo 標 digest_only
if ca_complete and has_digest:
    continue  # 0 請求
if ca_complete:  # digest 空 → 只補 digest
    todo.append((ci, src, False, True))
```

## 13. 統掃合併（digest 折進 analyzer，2026-09-06 `09-05-merge-scan-requests`）

### 13.1 Scope / Trigger
- Trigger：改動逐章預掃請求結構、`analyze_chapter[_once]` 回傳形狀、`source_digest`
  寫入路徑時必讀。本節修訂 §12 的 digest-only 語義（digest 獨立並行支已刪除）。
- 前置實證：離線 3 章試點 PASS（3/3 解析、`research/pilot-3chapters.md`）；
  1-req 全包（統掃+dialog）被拒：白名單自引用殺防線 + Dialog 8 次 max_tokens
  截斷實證 + 別名一致性丟失（PRD D5）。

### 13.2 Signatures
- `prompts.py::_UNIFIED_DIGEST_FIELD`：串接進 `ANALYZER_CHAPTER_SYSTEM` 本體
  （`$target_rules` 之後）；輸出 JSON 頂層首欄新增 `"digest"`（`$tgt_label`
  梗概，≤300 字，high-entropy 鑑別度；2026-10-29 r18-note-roles-split 第二輪追加：含親密
描寫的書須記 per-pair 關係/性進度，截斷語義 200→300）。`ANALYZER_CHAPTER_USER` 不動。
- `Analyzer.analyze_chapter[_once]` 回傳 `{"digest": str, "scope": dict}`
  sibling 鍵；`normalize_chapter_evidence` whitelist 不動（digest 先取後進閘）。
- `_map_chapter_evidence._run`：wave 內統掃 1 請；`source_digest` 由統掃 digest
  回填；digest 空 → 回退 `digest_chapter` 單請；`action_fingerprint` 經新模板重構。

### 13.3 Contracts
- 每章預掃邏輯請求：常規 1（統掃）；digest 空回退 +1；suspect_empty 重投 1
  （4000 窗）→ 上限 3（PRD D1 邏輯計數口徑，物理批切不計）。
- §12 digest-only 快捷改統掃-only：digest 缺失章重入 todo 跑完整統掃
  （todo tuple 4→3 元，`need_digest` 死管道已刪）。
- 指紋切換一次性重掃：模板變 → 舊指紋全失效 → 下次跑全書重掃一次，後穩定
  （重跑已完成書 → 續跑 0 analyze 請求）。

### 13.4 Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| 統掃 JSON 解析成功 + digest 非空 | 寫 `source_digest` + `chapter_analysis`，1 請求 |
| digest 空（模型未產） | 回退 `digest_chapter` 單請（stop rule），失敗域不放大 |
| `OutputTruncationError` | 不重試；`{digest:"",scope:{}}` + digest 回退；once 路徑 failure_kind 進狀態機 |
| `test_analyzer_json_examples_are_valid_json` | 必過（§13 禁第二 JSON 範例即為此守衛） |

### 13.5 Good / Base / Bad Cases
- Good：統掃 1 請回 `{digest, characters, terms, 6鍵}`，digest≤300 字中文（歷史驗證時為 200）。
- Base：digest 空 → 回退舊 digest 支，`chapter_analysis` 照常落盤。
- Bad：把 dialog speaker 併入統掃 JSON（白名單自引用 + 輸出爆炸，D5 已拒）。

### 13.6 Tests Required
- 契約更新檔：`test_analyzer_recovery.py`、`test_glossary_agents.py`、
  `test_style_vote.py`、`test_scope_skip_consistency.py`
  （`result["scope"]` / `result["digest"]` 新形狀；digest 回退 1+1）。
- 禁止為 prompt 模板新增專門單元測試（既有迴歸守衛：JSON 範例測試 +
  `test_analyzer_prompt_skeleton.py` 鍵集合斷言）。

### 13.7 Wrong vs Correct
#### Wrong
```python
# digest 指令 render 後追加含 $tgt_label 常量 → 字面殘留進 prompt（§2 不遞迴）
system += DIGEST_INSTRUCTION  # 內含 $tgt_label
```
#### Correct
```python
# 串接進 Template 本體（同 _ANALYZER_BILINGUAL_POLICY §5 模式），經 render 解析
ANALYZER_CHAPTER_SYSTEM = Template(... + "\n$target_rules" + _UNIFIED_DIGEST_FIELD)
```

## 14. 回饋身份映射化 + 稀釋干預實證（2026-09-06 `09-06-known-context-distill`）

### 14.1 Scope / Trigger
- Trigger：改動 `_render_accumulated` 輸出形狀、或重跑已完成書的逐章分析驗證
  回饋假說時必讀。本節關閉 §9.4 的渲染側（根治另行），並以干預實證確認稀釋假說。

### 14.2 Contracts（渲染層）
- `_render_accumulated` 四循環（bible chars/terms、fallback chars/terms）只渲染
  `  - target(source)[别名]`；gender 永不渲染；`source` 與 `target` 皆空 → 整行跳過
  （`()` 零出現）。`source` 有值、`target` 空 → 渲染 `  - (source)`（source_only 合法，
  不回退 `target or source` 顯示名，避免 `X(X)` 冗餘破形狀統一）。
- 檢出端（`normalize_chapter_evidence`、analyzer schema、prompt 模板）零動；
  rich 欄位留 `analysis.json`/bible/glossary-seed 鏈，只斷回流 analyzer 一條。

### 14.3 干預實證（全裸書 ch6/11/14/15，fingerprint 強制重投）
| 章 | 改前角色 | 改後角色 | 掉失實體是否全回 |
|---|---|---|---|
| ch6 | 1 | 6 | ✅ 柊木さん/与野（+莉々子ちゃん） |
| ch11 | 1 | 5 | ✅ 梅屋敷/龍田川（+柊木/与野） |
| ch14 | 4 | 7 | ✅ 龍田川/梅屋敷/莉々子 |
| ch15 | 1 | 5 | ✅ 静音/莉々子/羽根田/大海渡幸代 |
- 術語：ch6 0→9、ch15 0→15（R-18 回收）；ch11 12→5、ch14 22→6 為舊過收
  回落（舊表盡是二次元/ブルーレイ/マッキー類免裁決普通名詞，ch14 舊 22 條
  `HANDOFF_0906_1002` 已標疑過收）——計數不可比，以成分合criteria為準。
- digest 4/4 非空且 ≤200；bible chars 20→20，terms 129→131，synopsis 不變；
  glossary active 1035→1038（新收 R-18 術語再 seed，合法）。
- 副作用（by design，非 bug）：章證據變 → digest 門控觸發該 source 重 merge；
  本次 4 章重掃連帶 32 cheap vote-merge + 2 canon-proposal（`llm_request_logs.jsonl`
  1920 行；wave 並行故同 wave 雙請求時間戳成對）。

### 14.4 Gotcha：渲染層改動永不觸發重掃
> **Warning**: `action_fingerprint` 依 §11.7 把 `book_brief`/`known_context` 置空
> 後 hash——渲染層改動（本節這類）指紋恆等，重跑恒為 0 請求（2026-09-06 實測：
> 首跑 0 新請求）。要驗證回饋假說必須**清章 `meta["action_fingerprint"]**
> （`chapter_analysis`/`source_digest` 保留，僅刪指紋一鍵），再
> `trans-novel understand <epub> --chapters <csv>`。動手前整書狀態目錄先備份
> （`cp -r state/<book> state/BAK_<task>_<mmdd_hhmm>`）；源文件身份門
> （manifest `source_md5` vs 檔案位元組）須先過，檔名相近的重下載本會擋。
>
> 代價模型（本次實測）：4 章 ≈ 4 統掃 + 32 vote-merge + 2 proposal（全 cheap），
> wall 約 1 小時（thinking 模型尾部 5min+）；20min/章預算，後台 nohup + 輪詢，
> 勿用短 timeout 前台跑。

### 14.5 Good / Base / Bad Cases
- Good：干預後掉失實體逐字回歸（本節表），digest 合規，bible 規模穩定。
- Base：渲染改完 + 回歸綠（`test_chapter_bible_reconcile`/`test_analyzer_recovery`）
  即 A 檔驗收；B 檔重跑只為假說驗證，非必選。
- Bad：為觸發重掃去改 prompt 模板（無辜失效全書指紋致全量重掃）；或繞過
  `source_md5` 身份門跑別位元組同名書（污染狀態）。

### 14.6 Tests Required
- `test_chapter_bible_reconcile.py::test_render_accumulated_prefers_bible_over_raw_evidence`：
  `assertNotIn("男")`（gender 不渲染；既有回歸守衛翻轉，非新測檔）。
- 只讀渲染斷言（真書 `analysis.json`）：零 `，男`/`，女` 片段、零 `  - ()` 行、
  前後行數對比（本次 151→149）。

### 14.7 Wrong vs Correct
#### Wrong
```python
# 顯示名回退 target or source → source_only 條目渲染成冗餘 X(X)，破形狀統一
name = c.get("target") or c.get("source") or ""
lines.append(f"  - {name}({c.get('source', '')})")  # 柊木() 或 X(X)
```
#### Correct
```python
# 身份映射固定形狀；空 target 即空位，source 照印
source = c.get("source") or ""
target = c.get("target") or ""
if not source and not target:
    continue
lines.append(f"  - {target}({source}){alias_txt}")
```

## 15. understand 三步開關 + X-NER 雙軌（2026-09-07 `09-07-understand-rerunnable-xner`）

### 15.1 Scope / Trigger
- Trigger：改動 `understand` 命令的步驟開關、`UnderstandingRunOptions`、或 X-NER 雙軌語義時必讀。
- 本節記錄三步開關契約（extract/dialog/reduce）與 X-NER 雙軌聲明。

### 15.2 Signatures

```python
# trans_novel/cli.py:1263-1305
def understand(
    input: str,
    chapters: str | None = typer.Option(None, "--chapters", ...),
    extract: bool | None = typer.Option(None, "--extract/--no-extract", ...),
    dialog: bool | None = typer.Option(None, "--dialog/--no-dialog", ...),
    reduce: bool | None = typer.Option(None, "--reduce/--no-reduce", ...),
)
# 全關 → exit 2（對齊 nlp fix 互斥守衛風格）

# trans_novel/pipeline/orchestrator.py:503
def run_understanding(self, input_path, chapters=None, progress=None,
                     extract=True, dialog=True, reduce=True)

# trans_novel/pipeline/understanding.py:46
@dataclass
class UnderstandingRunOptions:
    chapter_indices: list[int] | None = None
    retry_empty_confirmed: bool = False
    run_extract: bool = True
    run_dialog: bool = True
    run_reduce: bool = True
```

### 15.3 Contracts

**三步開關（R1）**：
- `bool | None`，`None` = 預設全開；`--no-*` 顯式關。
- 全關 → usage error exit 2。
- 跳過的步驟記事件：`extract_skipped` / `dialog_skipped` / `reduce_skipped`。
- `migrate` 併入 reduce 前置（非獨立步驟）。
- 全開 invocation 與現行 byte-identical（R5）。

**X-NER 雙軌（R3/R4）**：

| 用途 | 軌 | 說明 |
|---|---|---|
| LLM 輸入（analyzer prompt、dialog batch_text、pack 預算） | `eff`（`source_annotated or source`） | 無標註時 `eff == source`，全路徑等價 |
| `normalize_chapter_evidence` 字面命中校驗 | 原文 `source` | 防 `<X-NER>` 標籤破壞 source 命中 |
| `action_fingerprint` 輸入 | `eff` 窗口 | `apply-nlp` 更新標註 → 指紋變 → 自動重投 |
| `_is_candidate` 候選門控 | 原文 `source` | 標點判定不受標籤干擾 |
| `_is_meta_chapter` / purge 語料 / fallback 舊預掃 | 原文 | 結構判定，不屬理解語義 |

**實作錨點**：
- `analyzer.analyze_chapter_once(source_text, ..., raw_source_text=None)`：
  prompt 用 `source_text`（eff），`normalize_chapter_evidence` 用 `raw_source_text`（raw source）。
  `raw_source_text` 為 None 時回退 `source_text`（無標註時兩者相同，向後相容）。
- `dialog_attribution._pack_contiguous` 預算用 `len(s.eff)`；`batch_text` 用 `seg.eff`。
- `understanding._map_chapter_evidence` todo tuple 升級 4 元組 `(ci, src, raw_src, digest_only)`；
  wave 閉包 default-arg 綁定（線程安全）。

### 15.4 Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| `--no-extract --no-dialog --no-reduce` | exit 2（usage error） |
| 單關任一步 | 該步 skip 事件 + 其餘步驟正常 |
| `--chapters` 指定 | 僅指定章做 recovery；範圍外 0 LLM |
| 同證據重跑（指紋未變） | 零 LLM、`analysis.json` 逐位元不變 |
| `apply-nlp` 改標註後重跑 | 指紋變 → 自動重投受影響章 |
| 無 `source_annotated` | `eff == source`，全路徑與現行 byte-identical |

### 15.5 Tests Required

- `tests/test_cli.py::test_understand_command_flag_passthrough`：旗標透傳斷言。
- `tests/test_cli.py::test_understand_command_all_off_exits_2`：全關 exit 2。
- `tests/test_evidence_merge.py::TestBuildStepGating`：skip 事件覆蓋（全關三事件 + 零 LLM；
  dialog-only / extract-only 部分組合）。
- 既有迴歸：`test_stable_rerun_byte_identical_no_merge`（R5 全開 byte-identical 守衛）。

### 15.6 Wrong vs Correct

#### Wrong
```python
# 三步全量跑、無開關 → 重入需全書重跑
def build(self, store, progress=None, options=None):
    self._map_chapter_evidence(...)
    self._prefill_dialog(...)
    self._finalize_bible(...)
```

#### Correct
```python
# 三步開關 + skip 事件 + X-NER 雙軌
if options and not options.run_extract:
    store.log_event("extract_skipped")
else:
    self._map_chapter_evidence(...)
if options and not options.run_dialog:
    store.log_event("dialog_skipped")
else:
    self._prefill_dialog(...)
if options and not options.run_reduce:
    store.log_event("reduce_skipped")
else:
    self._migrate_staging_if_needed(...)
    self._finalize_bible(...)
```

### 15.7 Gotcha：多行化 `with Progress` 內呼叫時勿 dedent（2026-09-07 P2 實證）

> **Warning**: `_understand_impl` 的 `orch.run_understanding(..., progress=cb)` 必須留在
> `with Progress(...) as prog:` 塊內（12 空格）。單行改多行加參時若 dedent 到 8 空格，
> 呼叫跑到 `with` 塊外——`cb` 打已關閉的 `prog`（Rich 不報錯，只凍結舊任務顯示），
> 長時間 `understand` 無實時進度。state/鎖/原子寫不受影響，故測試全綠、唯人工可見。
>
> **伴生測試缺口**：`tests/test_cli.py` 的 fake orchestrator 從不調 `progress`，
> progress 接線零覆蓋。改 `with Progress` 塊內呼叫時，人眼核對縮排（`sed -n` 看前導空格），
> 或補一個斷言 `progress` 被調用的測試。

### 15.8 dialog 角色過濾 + 指紋 re-entry（2026-09-12 `09-12-dialog-filter-reentry`）

- **Scope / Trigger**：改動 `understand dialog`（`_prefill_dialog`，understanding.py:530）的章級角色來源與 re-entry 閘時必讀。本節記錄 dialog 接線現成 `chapter_character_index` 過濾器 + 指紋驅動 re-entry 的契約。
- **SSOT 函式（只 import，不改）**：`agents/char_index.py:120` `chapter_character_index`；`understanding.py:88` `action_fingerprint`。
- **W1 過濾接線**：每章 `ch_speakers=[s.meta.get("speaker")...]` / `ch_annotated=[s.annotated_or_empty()...]` / `ch_text="\n".join(s.source...)+"\n"+"\n".join(ch_annotated)` → `chapter_character_index(characters, speakers=, annotated_texts=, chapter_text=)`；`filtered` 傳 `attribute_chapter`（取代 raw `characters`）。fallback 語意與 `translation.py:293-307` 逐字一致：空 → 全量 + `chapter_char_index_empty_fallback`；≤3 → 全量 + `chapter_char_index_small_passthrough`；書級非空但回退仍空 → `ValueError`。
- **W2 指紋 re-entry**：章級 `ch.meta["dialog_fingerprint"]`。輸入 = `"\n".join(s.eff...)+f"\n#canonical:{canon_hash}"`，`canon_hash=hashlib.md5(json.dumps(store.load_canonical() or {}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()`。閘：`stored_fp == dialog_fp and all(status in ("confirmed","mixed"))` → skip；否則 `attribute_chapter` 並寫指紋。舊章無 key → 視為需跑（向後相容）。
  - **`LEGACY`（2026-10-25 現況更正）**：上面的 `#canonical:{canon_hash}` 已不在實作內。現行輸入 = `"\n".join(s.eff) + "\n" + char_sig + "\n" + dialog_attributor.src`；閘 = `stored_fp == dialog_fp and not needs_rerun`，`needs_rerun = any(seg.meta["status"] in ("auto","unresolved"))`（canonical 變動改由 reduce 先於 dialog 摺入 `analysis.characters`，故 `char_sig` 即含之）。
  - **`+ agent src` 的成因與必要性（2026-10-25，實證）**：`Agent.__init__`（`agents/base.py:25`）綁 `self.src = config.source_lang`，而 config 為 `language.source: auto`；`apply_language`（`pipeline/runtime.py:336-358`）更新 8 個 agent 卻**漏掉 `dialog_attributor`**，其 `src` 停在 `"auto"`。`_is_candidate`（`agents/dialog_attribution.py:45-53`）對 `src != "ja"` 直接回 `False` → **零候選 → 零 LLM**，但 `_prefill_dialog` 仍無條件寫入 `dialog_fingerprint`，且舊指紋（`_analyzer_profile` 讀 `config.source_lang`＝已解析的 `ja`）與新值相同 → **永久不再重入**。現場：`state/全裸が合法の…` 全書 `llm_response` 無 dialog stage、60 章 `dialog_prefill segments=0`、3036 段 `meta.status` 全 `None`。修法兩處：`apply_language` 補上 `dialog_attributor`；指紋納入 agent src（使該類既有狀態必然失配，每章重問一次後收斂）。回歸見 `tests/test_dialog_prefill.py::TestDialogSourceLanguagePropagation`。
- **W3**：`attribute_chapter` 內部 `confirmed/mixed` 守衛（dialog_attribution.py:185-186）已足，勿加第二層；觀測事件 `dialog_char_filter`(chapter,total,filtered)。
- **指紋 messages 偏差（accept）**：實作用 `action_fingerprint(dialog_input, [], profile)`（空 messages）。design 允許；空 messages 時指紋只含 eff + canonical + profile，prompt 模板微調不觸發 dialog 重跑、唯內容變更才觸發——優於 `_fingerprint_messages` 模式。
- **不變式**：`extract`/`reduce` 不動；`nlp-fix fix` 不動 `segment.meta.status` → re-entry 必靠指紋（非清 status）；X-NER 空章 → `filtered == total`（回退全量）。

## 16. 終局歸併四契約：字段領地 / 殼解包 / seed 容錯 / 收斂封頂（2026-10-21/23 `10-21-bible-merge-kill-loop`）

### 16.1 Scope / Trigger
- Trigger：改動 `_resolve_votes` 決算規則、`vote_merge_character`/`vote_merge_term`
  的 LLM 回傳校驗、`seed_glossary` 的數值欄位解析、或 fallback/digest 收斂語意時必讀。
- 背景實證：`research/debug-findings.md`（task `10-21-bible-merge-kill-loop`）——
  四症狀同一根因：歸併邊界缺字段價值域契約 + fallback 無收口 → `int("22。6")`
  崩潰 + 每輪重投 ~400 LLM 調用永不收斂。

### 16.2 字段領地（field territory）——統一決算契約
- **不變式**：散文 union（`_union_clauses` 「。」拼接）只屬於 prose 字段。
- `_field_territory(leaf_key)`：`first_chapter` → `numeric`；
  `type`/`type_secondary`/`type_primary` → `controlled`；其餘 → `prose`。
- `_resolve_votes` 決算鏈：多數 → 抽樣 tie-break → **領地分流**：
  | 領地 | 平票+抽樣無值行為 |
  |---|---|
  | numeric | `str(min(int(v)))`（首章取早，零 LLM） |
  | controlled | 走 unresolved（交 LLM 自由裁決；conflict 行為與 identity 一致） |
  | prose | 原 `_union_clauses`（僅散文保留） |

### 16.3 殼解包（LLM 回傳包裹殼）契約
- `_unwrap_single_item_shell(data, primary_keys)`：
  - **主鍵聲明制**：角色歸併調用點傳 `("characters",)`，術語歸併傳 `("terms",)`。
  - 主鍵值為單元素 `list[dict]` → 取內層 dict（**不論**其他頂層鍵空/非空）。
  - 2026-10-22 vLLM（Qwen3.5-27B）實測殼形有三種：`{"characters":[x]}`、
    `{"characters":[x],"terms":[],"conflicts":[]}`（空附屬鍵）、
    `{"characters":[x],"terms":[y],"conflicts":[]}`（**非空**附屬鍵）。
    附屬鍵內容**不一定**是垃圾（實錄 terms[0]=「一三」＝源文本作者名字面，
    屬合法術語），但角色 endpoint 只收角色條目——語意是 **endpoint 白名單
    收束**（schema 防越權），不是內容判廢：附屬鍵被忽略，同名 canon 的術語
    歸併會帶證據重生成。
  - 主鍵缺席/多元素殼/非 dict → 原樣返回 → `_is_single_root_object` 照舊 fallback。
- **source 相符判定**：`source_mismatch` 改用 `_source_matches(llm_source, requested)`——
  NFKC + zhconv（zh-hant）+ 空白正規化後相等。2026-10-22 實證：LLM 對 canonical
  名 echo 常落簡體字形（`丁家的司機`→`丁家的司机`），逐字相等誤判 → 39/60 fallback。
  同義改寫（`傅若昕的男友`→`男友`）不在此列，照舊 fallback（canonical 名權威不讓渡）。
- **source 欄正名（accept 路徑，2026-10-22 主上定案）**：`merged["source"] =
  _source_form_on_accept(source, base, evidence)`——**源文本字面 form 優先**：
  requested canon 與抽樣/證據字面僅字形差異（且原始字串不同）→ 取證據字面，
  不得讓 target 字形漂移反向固化為 master（本書實證：章 evidence 字面＝簡體
  `丁家的司机`，而舊 record source＝繁體 `丁家的司機` target=null 是歷史
  target-form 漂移）；同義改寫/證據無字形相近字面（LLM 合成 master 如
  `丁市長`）→ requested 原樣。canon 身份鍵/digest keying 不動（仍按當輪 canon
  幾鍵，下輪 canon 重映射後自然齊平）。rebuild 需同人 source 去重（本輪 merge
  產物優先），否則正名後會殘留同 source 重複記錄。
- **stale seed 字形收束（reconcile 前置，簡繁雙軌治本）**：
  a) `unmapped_chars` 判定變體感知——raw 與既有 master 併形即視為已映射，
     不進 canonicalize、不標 retryable（canonicalize fallback 的
     `upsert_character_master(retryable=True)` 會把 stale raw 升級成第二 master，
     research 附錄四實證）；`_source_form_on_accept` 候選規則＝**章證據字面
     SSOT 優先**（變體→取證據字面、同形→requested），base（抽樣 seed）僅
     全空證據時抄用，不得覆寫證據字面；
  b) master 對 master 同形異寫收束為一 canon：master 選章證據字面側；敗方
     master rows 由 rebuild 的 `all_char_sources` 過濾丟棄，digest 以勝出
     master 重算一次（單輪一次性重 merge 成本，之後齊平）；
  c) **canonicalize accept 路徑防護（附錄五）**：proposal canonical 名由 LLM
     自選（實證挑繁體 `孫燕姿`/`老大爺` 與既有簡體 master 平行雙軌）——
     提案名與既有 master 僅字形差異 → 併入既有 master（aliases ∪ 提案名），
     **不新建 master row**；master 集合單調不增，否則 digest key 每輪漂擺
     kill-loop（run8 收斂成果被 run9 提案覆滅的實錄）。

### 16.4 seed 邊界數值容錯
- `seed_glossary` 對 `first_chapter` 一律走 `_parse_first_chapter(val)`：
  int 原樣；float 截斷；str 取其中全部整數的 `min`（`"22。6"` → 6，不再崩
  `invalid literal for int()`）；bool/None/無整數 → 0。
- **禁止**在歸併層對該值用裸 `int()`——舊 `analysis.json` 的污染值必須能過。

### 16.5 A4 digest 命中零 LLM 回填
- `_reduce_terms_v2` digest 命中但 `analysis["terms"]` 缺 entry（上輪 crash 後
  失步）→ 從 `existing_by_source`/sampling/首條 evidence 零 LLM 回填最小 entry +
  `term_digest_entry_backfill` 事件；`terms_backfilled` 強制 save。

### 16.6 B2 收斂封頂（fallback retry 有界）
- **R3 語意保留**：fallback 不寫新 digest（term `terms_digest` pop / char
  `characters_digest` 過濾 `_char_fallback_set | _capped_canons`）→ 舊 stored
  digest 合併保留 → digest mismatch 供重試。
- **封頂**：同一 canon，證據 digest 與上次失敗記錄相同（`fail_digest == digest`）
  且連續失敗 `merge_fail_streak >= 2` → 本輪零 LLM：terms 復用
  `existing_by_source[canon]`；characters 復用 `load_character_index(analysis)[canon]`；
  記 `bible_remerge_capped` 事件。證據真變更（digest 變）→ 不封頂，照常重投。
- streak 持久化在 entry 記錄上（`merge_fail_streak` + `merge_fail_digest`）；
  成功歸併清除。
- **被壓縮前實證坑**：streak 落盤依賴 save——若該輪 `chars_changed/terms_changed`
  全 False，digest 門 early-return 會丟 streak → `_reconcile_bible` 的
  `terms_changed` 必須含 `bool(term_fallbacks)`（B2 修）。
- **封頂 canon 的 conflict 行**：不參與 F1 剪枝（`master not in _capped_canons`），
  缺席會讓人工閉環失去衝突記錄。
- **Gotcha（封頂 ≠ digest_hit）**：封頂 canon 永遠在 `needs_merge` →
  `chars_changed` 為 True → `bible_merge_skipped` 事件不會出現；真實 LLM 成本
  已為零，跳過事件的缺席不是回歸。要觸發重試：清 entry 的 `merge_fail_streak`
  或使該 canon 證據/aliases 變更。

### 16.7 Tests Required
- `tests/test_canonical_vote.py`：領地分流、`_parse_first_chapter`、
  `_unwrap_single_item_shell`（含 primary_keys 語意 + 越權附屬鍵）、
  `TestSeedGlossaryFirstChapter`、`test_b2_remerge_capped_after_repeat_fallbacks`。
- `tests/test_evidence_merge.py`：A2 殼解包寫 digest（
  `test_a2_single_shell_unwrapped_writes_digest`）、角色封頂零 LLM
  （`test_b2_character_remerge_capped_after_repeat_fallbacks`）。

### 16.8 Wrong vs Correct
#### Wrong
```python
# 受控/數值字段也走散文 union → "22。6" 落盤 → int() 崩潰
resolved[leaf_key] = _union_clauses(winners)          # first_chapter 平票
int(entry["first_chapter"])                          # seed 邊界裸 int()
# fallback 永遠重投 LLM（同證據 8 輪 × 66 canon = kill-loop）
```
#### Correct
```python
if _field_territory(leaf_key) == "numeric":
    resolved[leaf_key] = str(min(_parse_first_chapter(v) for v in winners))
fc = _parse_first_chapter(entry.get("first_chapter", 0))   # seed 邊界
if fail_streak >= 2 and fail_digest == digest:
    ...  # 封頂：零 LLM 復用既有結果
```
