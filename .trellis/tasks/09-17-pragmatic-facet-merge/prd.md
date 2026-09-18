# Pragmatic facet-aware character merge

## Goal

Facet-aware character merge: vote only when chapter evidence describes the
same facet with conflicting values; otherwise union by meaning (different
facets coexist), never pick-one-winner across facets. Kill placeholder votes.
Design C (hybrid, user verdict 2026-09-17): deterministic layer kills
placeholders + dedups + direct-unions non-conflicting values; only genuine
same-facet conflicts go to LLM, with a prompt that says "coexisting contexts
union, vote only on mutual exclusion".

## Requirements

- R1. Placeholder values count as absence in voting. Corpus-fixed list
  (`research/merge-dataset-review.md` placeholder census): 未在本章直接描寫
  (3×7 keys), 未詳述 (8 leaf occurrences), plusschw 空/None/不明/未知
  (already absence). Compound values carrying real info alongside a
  placeholder (e.g. 第一人稱未詳述；稱呼主角用「波多江」) are design-phase
  scope: strip the placeholder segment, keep the real segment.
- R1b. Unknown-vocabulary contract: the ONLY legal unknown literal is 不明.
  Prompts (chapter-evidence extraction + vote_merge adjudication) must say so;
  the evidence-ingest boundary funnels residual variants to 不明, so the
  existing vote-absence logic covers everything. Old on-disk chapters keep a
  vote-side safety net (recognize the R1 list as absence even if not
  normalized).
- R2. Same-facet conflicting values → majority / sampling tie-break / LLM,
  as today. Different-facet values → semantic union, not a vote.
- R3. When LLM returns empty for a field with known chapter-evidence values,
  per-subkey evidence fallback must rescue known values (today
  `vote_merge_character` keeps the empty LLM output; the `:1181` fallback
  skips truthy-but-empty pragmatics dicts).
- R4. No new CLI commands. `character merge` / reduce-only `understand`
  behavior improves in place.
- R5. Union length policy (user verdict 2026-09-17): per sub-facet keep
  top-1 by majority count; among same-count candidates keep the
  highest-entropy (most specific) sentence — E CUP beats 巨乳. Compound
  values split into sentences/clauses first, so distinct facts survive as
  separate union members instead of one blurred pick.
- R6. No dedicated prompt unit-test files; deterministic regressions updated
  in place.
- R7. Identity fields (`target`/`reading`/`gender`) NEVER union. Tie with no
  valid sampling value → unresolved → LLM only. (Live bug 2026-09-17: reading
  merged into `おおみわたるこうよしろじゅう。おおあみわた ゆきしろ。…`.)
- R7b. Existing-master identity keep-wins: master naming is manual (nlp-fix).
  Merge never overwrites a known `source`/`target`/`aliases`/`reading` of an
  existing master record — vote/union/LLM only FILL when absent. (Live: only
  2/18 records carry manual flag, so flag-gating alone does not protect.)
- R8. Placeholder matching generalizes beyond exact strings: census the
  variant family in-corpus first (e.g. `日常中未描寫`), then match by
  prefix/pattern, never by imagination. No new placeholder kinds without a
  corpus anchor + test.
- R9. Digest-save filter bug (live 2026-09-17): `characters_digest` is keyed
  by canon but `understanding.py:1542` filters by raw-source membership
  (`all_char_sources`), silently dropping digests of canons whose master name
  never appears as a raw source (7 mains lost digests after a full re-merge).
  Filter by canon membership (`all_char_canons`).
- R10. Conflict canon-remap (live 2026-09-17): `character_conflicts` holds
  both stale short names (波多江/柊木/莉々子/静音…) and current masters —
  F1 removal only matches current names, so stale rows grow unbounded (177).
  On load, remap stale `canonical` through the current master/alias index;
  drop unmappable orphans with a log event.

## Acceptance Criteria

- [ ] 大海渡幸代 re-merge: 7 pragmatics keys non-empty; ch17 placeholder
  absent from output (fake-LLM-empty + rich-evidence regression test).
- [ ] 与野 pattern: 未詳述 can no longer win via sampling tie-break.
- [ ] Synthetic tie: E CUP beats 巨乳 (specificity); multi-clause union
  capped at 3, deterministic order.
- [ ] Placeholder census values never win a vote (unit tests over R1 list).
- [ ] `uv run ruff check trans_novel/ tests/` green; targeted pytest green;
  unchanged-evidence re-run stays byte-identical.

## Notes

- Trigger case: 大海渡幸代 pragmatics 7 欄全空 despite rich ch5/ch15
  evidence — 4-way tie incl. a placeholder vote → sampling empty →
  unresolved → cheap LLM returned empty → kept.
- Follows `09-16-character-commands-trim` (commit 3b80b4b).
