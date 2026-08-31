# Implement: Runtime vs Orchestrator Unify

## Phase 1: Dead Code + Cleanup（低風險，可獨立提交）

### 1.1 刪除 DEPRECATED evidence/understanding methods
**目標**: 刪除 Orchestrator 中所有已遷移到 UnderstandingService 的 legacy methods
**方法列表**（orchestrator.py）:
- `_render_accumulated` (1366-1416)
- `_accumulate_evidence` (1422-1476) + nested `_collect()`
- `_evidence_digest` (1477-1484)
- `_build_canonical_maps` (1486-1520)
- `_reconcile_bible` (1521-1583) + nested `_mapped_sources()`
- `_finalize_style` (1852-1892)
- `_narrative_source_corpus` (1893-1922)
- `_term_kept` (1923-1930)
- `_plan_meta_purge` (1932-1998)
- `purge_meta_evidence` (1999-2063) + nested `_kept()`
- `_reduce_terms` (2064-2109)
- `_reduce_terms_v2` (2110-2212)
- `_glossary_aliases` (2213-2226)
- `_sync_glossary_aliases` (2227-2320)
- `_is_meta_chapter` (2321-2346)
- `_collect_style_notes` (2347-2374)
- `_gather_style_evidence` (2375-2408)
- `_style_evidence_digest` (2409-2428)
- `_reduce_chapter_evidence` (2429-2510)
- `_bind_llm_events` (2511-2516)
- `_load_overlay_annotations` (1332-1365)

**驗證**:
```bash
# 確認無外部呼叫者
grep -rn "_render_accumulated\|_accumulate_evidence\|_evidence_digest\|_build_canonical_maps\|_reconcile_bible\|_finalize_style\|_narrative_source_corpus\|_term_kept\|_plan_meta_purge\|purge_meta_evidence\|_reduce_terms\|_glossary_aliases\|_sync_glossary_aliases\|_is_meta_chapter\|_collect_style_notes\|_gather_style_evidence\|_style_evidence_digest\|_reduce_chapter_evidence\|_bind_llm_events\|_load_overlay_annotations" trans_novel/ --include="*.py" | grep -v "test_\|orchestrator.py\|\.pyc"
# 預期: 0 結果（或僅 orchestrator.py 內部引用）
```

**驗收**:
- `uv run ruff check trans_novel/pipeline/orchestrator.py` 無 F821
- `uv run pytest tests/test_orchestrator.py -q` 全 passed（除已知 flaky）
- orchestrator.py 行數下降 ~1000+

### 1.2 刪除 legacy review/polish batch methods
**目標**: 刪除 `_review_chapter`, `_process_batch`, `_run_chapter_polish_pass`, `run_polish`
**前提**: 確認無外部呼叫者

**驗證**:
```bash
grep -rn "_review_chapter\|_process_batch\|_run_chapter_polish_pass\|run_polish" trans_novel/ --include="*.py" | grep -v "test_\|orchestrator.py\|\.pyc\|DEPRECATED"
# 預期: 僅 test_orchestrator.py 中有引用（需同步刪除對應測試）
```

**附帶**: 刪除對應測試（`TestStyleAnalysis`, `TestReduceChapterEvidence`, `TestOrchestrator` 中測試 legacy methods 的 test cases）

**驗收**:
- `uv run ruff check .` 無新增 errors
- `uv run pytest -q` 基線不退化

### 1.3 刪除 duplicate agents
**目標**: 從 `Orchestrator.__init__` 中刪除：
- `self.polisher = Polisher(...)` → 改由 services 從 Runtime 取
- `self.backtrans = BackTranslator(...)` → 改由 services 從 Runtime 取
- `self.reviewer = Reviewer(...)` → 改由 services 從 Runtime 取
- `self.translator = Translator(...)` → 改由 services 從 Runtime 取

**附帶**: 清理相關 imports（`Polisher`, `BackTranslator`, `Reviewer`, `Translator`, `POLISH_MODES`）

**驗證**:
```bash
grep -rn "orch\.polisher\|orch\.backtrans\|orch\.reviewer\|orch\.translator" trans_novel/ --include="*.py" | grep -v "test_\|orchestrator.py"
# 預期: 0 結果
```

**驗收**:
- `test_architecture_boundaries.py` 中 4 個故意失敗 → 翻綠
- `uv run pytest tests/test_architecture_boundaries.py -q` 全 passed

## Phase 2: Review Backtrans Migration

### 2.1 遷移 `_run_backtranslate_sample` 到 ReviewService
**現狀**: Orchestrator 持有 `self.backtrans`，`run_review()` 呼叫 `_run_backtranslate_sample()`
**目標**: ReviewService 自行管理 backtranslation sampling

**步驟**:
1. ReviewService `__init__` 或 `run_session` 接受 `backtrans` 參數（從 Runtime 取）
2. 將 `_run_backtranslate_sample` 邏輯移入 ReviewService
3. Orchestrator `run_review()` 改為直呼 ReviewService 的新方法
4. 刪除 Orchestrator 的 `self.backtrans` 和 `_run_backtranslate_sample`

### 2.2 遷移 `_run_consistency_qa` 到 ReviewService
**現狀**: Orchestrator 建立 `ConsistencyChecker`，`run_review()` 呼叫 `_run_consistency_qa()`
**目標**: ReviewService 管理 consistency QA

**步驟**:
1. ReviewService 新增 `run_consistency_qa(store, glossary)` 方法
2. Orchestrator `run_review()` 改為直呼 ReviewService
3. 刪除 Orchestrator 的 `_run_consistency_qa`

**驗收**:
```bash
uv run pytest -q --ignore=tests/test_docx.py
# 基線: 1301 passed / 77 failed / 12 skipped（不得退化）
```

## Phase 3: Thin Facade 驗證

### 3.1 Orchestrator 行數確認
```bash
wc -l trans_novel/pipeline/orchestrator.py
# 預期: <800 行（從 3905 行下降）
```

### 3.2 架構邊界測試全綠
```bash
uv run pytest tests/test_architecture_boundaries.py -q
# 預期: 5 個原故意失敗全翻綠
```

### 3.3 ruff + type-check
```bash
uv run ruff check .
uv run mypy trans_novel/pipeline/orchestrator.py  # if configured
```

### 3.4 構造案例驗證 backtrans 同步
```python
# 驗證 Runtime 和 ReviewService 使用同一 backtrans 實例
# 不存在 auto vs ja 分叉
```

## Rollback Points

- **Phase 1 完成後**: 可獨立提交，risk 最低
- **Phase 2 完成後**: review 行為不變，但需驗證 backtrans sampling
- **Phase 3**: 純驗證，不改代碼

## 不做什麼

- 不新增 thin wrapper 或小類
- 不動 services 已正確實現的邏輯
- 不重構 NLP methods（保留原位）
- 不動 `_sample_text`（仍被 language detection 使用）
- 不動 `_finish_steps_locked`（step router 核心邏輯）
- 不順手格式化或重排
- 不 push / PR
