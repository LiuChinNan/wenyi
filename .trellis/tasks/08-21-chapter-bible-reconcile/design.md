# Design: 逐章证据增量归并回 book-scope bible

## 1. Scope / Trigger
- Trigger: 用户选 option C——逐章后增量归并新角色/术语回 bible，并反馈给下一章。
- 变更落在 `orchestrator.py` 的逐章循环与 `_render_accumulated`；复用现有 `_merge_bible` 与
  `analyzer.merge_character_bible`。

## 2. 当前数据流（事实）
- prescan: `analyze(sample)` → `seed_glossary` → `save_analysis(analysis)` (`:821-824`)。
- 逐章: `known_context = _render_accumulated(store)` (`:1310`，来自 raw evidence)
       → `analyze_chapter(src, book_brief, known_context)` (`:1312`)
       → `save_character_evidence`/`save_term_evidence` (`:1322-1323`)
       → `save_chapter` (`:1320`)。
- 结尾归并 `_merge_bible` (`:1500-1569`): 按 source 算 `evidence_digest`，仅 `needs_merge` 的 source
  调 `merge_character_bible`（per-source strong LLM），写回 `analysis["characters"]` + `save_analysis`。

## 3. 目标数据流（option C）
逐章循环每轮：
  1. `analyze_chapter(src, book_brief, known_context=bible_brief)`  ← 改自 bible
  2. `save_character_evidence` / `save_term_evidence`
  3. `_incremental_reconcile(store, book_brief)`  ← 复用 `_merge_bible` 的 digest 逻辑，
     仅对「本章新 source / 证据变化 source」做 `merge_character_bible`，更新 `analysis["characters"]`
     + `save_analysis`
  4. （下一章）`known_context` 渲染自 `analysis["characters"]`（bible），fallback raw evidence

## 4. Contracts
- `_incremental_reconcile(store, book_brief)`:
  - 入: RunStore, book_brief
  - 出: 更新 `analysis["characters"]`/`["terms"]`（仅新/变化 source 的 rich 条目）
  - 复用: `needs_merge` digest 判定 (`:1507-1512`)；`merge_character_bible` (`:1528`)
  - 冻结既有: 已存在 source 的 rich 字段保持；新证据只 append 新别名/笔记（append-only 合并）
- `known_context` 来源: `_render_accumulated` 改为优先读 `analysis["characters"]`（bible），
  `load_analysis()` 为空时退化为 raw evidence。

## 5. Validation & Error Matrix
| 条件 | 行为 |
|------|------|
| 本章无新 source 且证据未变 | `bible_merge_skipped`（digest 命中），零 LLM |
| 本章出现新 source | 对该 source 调 `merge_character_bible` 一次，写 bible |
| 既有 source 新章补笔记 | append-only 吸收，不覆写既有 note |
| `load_analysis` 为空 | `known_context` fallback raw evidence（向后兼容） |
| `merge_character_bible` LLM 失败 | 回退抽样/证据 entry（Agent 契约），不中断循环 |

## 6. Good / Base / Bad
- Good: 21 章书，每章平均 1-2 新角色 → ~25 次增量 merge，远低于「每章全量重归并」的 21×N。
- Base: 与现有结尾 `_merge_bible` 行为一致（digest 门控）。
- Bad: 每章无差别全量重归并（option B，已否）；或把 raw evidence 当 bible 直接覆盖。

## 7. Tests Required
- 单元: `_incremental_reconcile` 只 merge `needs_merge` 的 source（mock store，断言 LLM 呼叫次数=新 source 数）。
- 单元: 既有 source 的 note 不被后续章覆写（append-only 断言）。
- 单元: `_render_accumulated` 在有 bible 时渲染 bible、无 bible 时退化 raw evidence。
- 集成: 真实书重跑，events.jsonl 含 `bible_character_merged` 且仅新/变化 source，无 `bible_merge_skipped` 误吞。

## 8. Wrong vs Correct
### Wrong
```python
# 每章全量重归并（option B，昂贵 + 错误复利）
for ci, src, _ in todo:
    analyze_chapter(...)
    save_evidence(...)
    full_remerge_all_sources()   # 每章重 merge 全部 source
```
### Correct
```python
for ci, src, _ in todo:
    analyze_chapter(src, book_brief, known_context=bible_brief)
    save_evidence(...)
    _incremental_reconcile(store, book_brief)  # digest 门控，仅新/变化 source
```
