# Design: Runtime vs Orchestrator Unify

## Architecture Map (現狀)

```
CLI (cli.py)
  ├─ orch.run()              → Orchestrator._run_locked → services
  ├─ orch.run_all()          → Orchestrator.run_steps → services
  ├─ orch.run_review()       → ReviewService + legacy backtrans/consistency
  ├─ orch.run_polish()       → DEPRECATED, full legacy impl (130行)
  ├─ orch.apply_nlp_annotate() → NLP pipeline
  └─ Orchestrator._pack_contiguous() → static util

Orchestrator (3905行, God Object)
  ├─ __init__: 建 Agent × 4 (duplicate of Runtime)
  ├─ 5 個 services (Preparation, Translation, Review, Report, Assembly)
  ├─ 5 個 duplicate agents (polisher, backtrans, reviewer, translator, extractor)
  ├─ ThreadPool + Lock
  ├─ ~30 個 legacy domain methods (evidence/understanding/style/terms)
  └─ ~5 個 NLP methods

PipelineRuntime (342行)
  └─ 唯一 Agent 持有者（設計意圖），但 Orchestrator 忽略此設計
```

## Target Architecture (終態)

```
CLI (cli.py)
  ├─ orch.run()              → services (through Orchestrator thin adapter)
  ├─ orch.run_all()          → services
  ├─ orch.run_review()       → ReviewService
  ├─ orch.apply_nlp_annotate() → NLP pipeline
  └─ Orchestrator._pack_contiguous() → static util

Orchestrator (<500行, pure adapter)
  ├─ __init__: 建 Runtime, 不再自建 Agent
  ├─ 5 個 services
  ├─ 0 個 duplicate agents
  ├─ 0 個 ThreadPool
  ├─ 0 個 legacy domain methods
  └─ 0 個 evidence/understanding methods

PipelineRuntime (342行)
  └─ 唯一 Agent 持有者（已實現）
```

## 設計決策

### D1: Orchestrator 刪除 duplicate Agent
- **現狀**: `__init__` 建立 `self.polisher`, `self.backtrans`, `self.reviewer`, `self.translator`（4 個），與 Runtime 重複
- **決策**: 刪除。Agent 由 Runtime 持有，services 從 Runtime 取
- **影響**: `run_polish()` 使用 `self.polisher` → 需遷移到 PolishService
- **影響**: `_run_backtranslate_sample()` 使用 `self.backtrans` → 需遷移到 ReviewService

### D2: `_run_backtranslate_sample` + `_run_consistency_qa` 遷移
- **現狀**: 由 `run_review()` 呼叫，使用 Orchestrator 的 `self.backtrans` 和 `self.config`
- **決策**: 移入 `ReviewService`（或作為 `run_review` 的私有 helper 在 service 層）
- **理由**: 這兩個方法只在 review 流程中使用，屬於 review domain

### D3: Legacy evidence/understanding 方法全部刪除
- **方法列表**（~1100 行）：
  - `_render_accumulated`, `_accumulate_evidence`, `_evidence_digest`
  - `_build_canonical_maps`, `_reconcile_bible`, `_finalize_style`
  - `_narrative_source_corpus`, `_term_kept`, `_plan_meta_purge`
  - `purge_meta_evidence`, `_reduce_terms`, `_reduce_terms_v2`
  - `_glossary_aliases`, `_sync_glossary_aliases`
  - `_is_meta_chapter`, `_collect_style_notes`, `_gather_style_evidence`
  - `_style_evidence_digest`, `_reduce_chapter_evidence`
- **理由**: 全部已遷移到 UnderstandingService（B3），且有 DEPRECATED 標記
- **驗證**: grep 確認無外部呼叫者

### D4: `_review_chapter` + `_process_batch` 刪除
- **方法列表**（~340 行）：
  - `_review_chapter` (325-620): 由 ReviewService 覆蓋
  - `_process_batch` (650-692): 由 TranslationService 覆蓋
  - `_run_chapter_polish_pass` (636-648): 由 TranslationService 覆蓋
- **理由**: services 已有對應實現，Oracle confirmed

### D5: `run_polish()` 刪除
- **現狀**: DEPRECATED（2026-08-29），CLI `polish` 已直呼 PolishService
- **理由**: 無外部呼叫者

### D6: NLP methods 保留但不動
- **方法**: `_resolve_ner_dict_state`, `_run_nlp_annotate`, `apply_nlp_annotate`, `_nlp_digest_map`
- **理由**: 仍由 CLI `prepare-nlp` 直接呼叫，且無 service 層覆蓋
- **注意**: 這些方法不是 domain logic，是 NLP 工具鏈整合

### D7: `_finish_steps_locked` 保留
- **理由**: 雖然它組合了 review/report/assemble，但它是 Orchestrator 作為 step router 的核心邏輯
- **簡化**: 刪除 legacy methods 後，此方法自動變乾淨

## 刪除清單（方法級）

| 方法 | 行數 | 狀態 | 呼叫者 |
|------|------|------|--------|
| `_review_chapter` | ~295 | DEPRECATED | run_review (legacy callback) |
| `_process_batch` | ~43 | DEPRECATED | _run_locked (已被 services 覆蓋) |
| `_run_chapter_polish_pass` | ~13 | wrapper | _run_locked |
| `run_polish` | ~130 | DEPRECATED | CLI (已直呼 PolishService) |
| `_run_backtranslate_sample` | ~17 | 需遷移 | run_review |
| `_run_consistency_qa` | ~9 | 需遷移 | run_review |
| `_render_accumulated` | ~50 | DEPRECATED | _reconcile_bible (內部) |
| `_accumulate_evidence` | ~55 | DEPRECATED | _render_accumulated |
| `_evidence_digest` | ~8 | DEPRECATED | _build_canonical_maps |
| `_build_canonical_maps` | ~35 | DEPRECATED | _reconcile_bible |
| `_reconcile_bible` | ~60 | DEPRECATED | _finalize_style |
| `_finalize_style` | ~40 | DEPRECATED | run_all context |
| `_narrative_source_corpus` | ~30 | DEPRECATED | _finalize_style |
| `_term_kept` | ~8 | DEPRECATED | _reduce_terms |
| `_plan_meta_purge` | ~65 | DEPRECATED | purge_meta_evidence |
| `purge_meta_evidence` | ~65 | DEPRECATED | run_all |
| `_reduce_terms` | ~45 | DEPRECATED | purge_meta_evidence |
| `_reduce_terms_v2` | ~100 | DEPRECATED | purge_meta_evidence |
| `_glossary_aliases` | ~15 | DEPRECATED | _sync_glossary_aliases |
| `_sync_glossary_aliases` | ~95 | DEPRECATED | run_all |
| `_is_meta_chapter` | ~25 | DEPRECATED | purge_meta_evidence |
| `_collect_style_notes` | ~28 | DEPRECATED | _gather_style_evidence |
| `_gather_style_evidence` | ~35 | DEPRECATED | _finalize_style |
| `_style_evidence_digest` | ~20 | DEPRECATED | _finalize_style |
| `_reduce_chapter_evidence` | ~80 | DEPRECATED | _finalize_style |
| `_sample_text` | ~50 | 保留 | _run_locked (language detect) |
| `_bind_llm_events` | ~6 | DEPRECATED | _run_locked |
| `_load_overlay_annotations` | ~30 | DEPRECATED | _run_locked |

**預估刪除行數**: ~1500+ 行（不含已刪的 ~2455 行）

## Risk Assessment

| 風險 | 等級 | 緩解 |
|------|------|------|
| 刪除 methods 後測試失敗 | Medium | 先 grep 呼叫者，逐步刪除 |
| `_run_backtranslate_sample` 遷移引入 bug | Low | 構造案例重現（handoff §根因證據） |
| NLP methods 殘留 domain logic | Low | 這些是工具鏈整合，非 domain |
| test_architecture_boundaries 不翻綠 | Low | 刪除 duplicate agents 後自動翻綠 |
