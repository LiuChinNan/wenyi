# Design: facet-aware character merge (C hybrid)

> Task `09-17-pragmatic-facet-merge`. Deterministic union first, LLM only for
> genuine same-facet mutual exclusion. No new CLI. Character path only.

## 1. Boundaries

Touch:

- `trans_novel/agents/analyzer.py` — absence set, clause-strip helper,
  `_count_votes` / `_resolve_votes` union step, `vote_merge_character`
  per-subkey rescue. Shared helpers (`_is_unknown_value`) gain a
  character-evidence placeholder list; term path behavior unchanged
  (placeholders are absence markers everywhere, terms rarely carry them).
- Analyzer evidence prompts + `vote_merge_*` prompts — 不明-only wording.
- Tests in place (`test_canonical_vote.py`, reconcile/identity/cli suites).

Don't touch: CLI surface, `vote_merge_term` logic, glossary.db,
pipe/test.sh scripts, stored state files (no migration of on-disk chapters).

## 2. Contracts

### 2.1 Absence set (vote-side)

`None`, blank, `不明*`, `未知*` (existing) plus corpus-fixed
(`research/merge-dataset-review.md`): `未在本章直接描寫`, `未詳述`.
Matching: exact string OR the string as a standalone clause (see 2.3).
Vote-side recognition is a backstop for old on-disk chapters; new evidence
is funneled to 不明 at ingest (2.2).

### 2.2 不明-only vocabulary funnel (ingest boundary)

- Prompts instruct: unknown → literal `不明`, no invented variants.
- Ingest normalization maps residual variants (2.1 list) → `不明` before
  state write, so `_count_votes` never sees them on fresh runs.
- Compound values (`第一人稱未詳述；稱呼主角用「波多江」`): split into
  clauses, drop placeholder clauses, keep real segments (same splitter as
  2.4, applied at ingest).

### 2.3 Same-facet vote (unchanged core)

Unique plurality → win (`多数`); tie → sampling tie-break ONLY if the
sampling value is known (not in absence set — closes the 与野→未詳述 hole:
`_resolve_votes` currently accepts any non-`不明` sampling value);
else unresolved → LLM. Leaf granularity stays (pragmatics 7 keys already
are facets).

**R7 amendment (2026-09-17 live bug): identity leaves
(`target`/`reading`/`gender`, top-level or nested) NEVER take the 2.4 union
path. Tie + no valid sampling → unresolved → LLM. Union is for descriptive
coexistence, not identity.**

### 2.4 Different-facet union + R5 cap (new, deterministic, zero LLM)

Applies per NON-IDENTITY leaf key when voting yields no unique winner:

1. Clause-split every known candidate (`。；！？!?\n` + `；`), drop
   empties/placeholders, exact-dedup. Single clause left → win.
2. Else order clauses by (parent value vote count desc, specificity desc),
   keep top **N=3**, join with `。`. Specificity = CJK/alnum char count
   (length proxy for entropy: `E CUP` outranks `巨乳`; longer specific
   beats vague). Deterministic; no LLM synthesis.
3. Record reason `並存` (new reason string alongside 多数/抽样) so conflicts
   log distinguishes union from vote.

### 2.5 Per-subkey rescue (R3)

If LLM returns empty/unknown for a sub-key that has known evidence values
(or a 2.4 union result), fill from evidence/union. Fixes the 大海渡幸代
hole: truthy-but-empty 7-key dict no longer bypasses fallback
(`analyzer.py:1181` covers top-level fields only).

### 2.6 LLM adjudication prompt (narrowed role)

`vote_merge_character_*`: "coexisting contexts union, vote only on mutual
exclusion; unknown → 不明". LLM sees only true-conflict keys; union and
absence are settled before the call.

### 2.7 Existing-master identity keep-wins (R7b, live 2026-09-17)

Master naming is manual (nlp-fix). Merge is descriptive-only for identity:
a known `source`/`target`/`aliases`/`reading` on an existing master record
is NEVER overwritten by vote/union/LLM — these paths only FILL when the
existing value is absent/unknown. (Flag-gating alone is insufficient: only
2/18 live records carry `manual`.) Reading tie without valid sampling goes
unresolved → LLM, but LLM output must not overwrite a known existing
reading (prefer-known toward existing).

### 2.8 Digest-save filter + conflict remap (R9/R10, live 2026-09-17)

- `understanding.py:1542`: `characters_digest` is canon-keyed; filter the
  save by canon membership (`all_char_canons`), NOT raw-source membership
  (`all_char_sources`). The old filter silently drops digests of canons
  whose master name never appears as a raw chapter source (7 mains lost
  digests after a proven full 9-way re-merge; only 大海渡幸代/ＯＬさん
  survived because their master names double as raw sources).
- Conflict load: remap stale `canonical` names through the current
  master/alias index before F1 removal (stale short names like 波多江/柊木/
  莉々子/静音 otherwise accumulate forever — 177 rows observed). Drop
  unmappable orphans with a log event (info preserved nowhere else → keep
  the row? No: orphan = canon unknown to current index AND no evidence;
  drop + `conflict_orphan_dropped` event).

## 3. Data flow

```
ingest normalize (2.2) → _count_votes w/ absence set (2.1)
  → _resolve_votes same-facet vote (2.3)
  → tie/multi → deterministic union+cap (2.4, reason 並存)
  → residual true conflicts → LLM w/ narrowed prompt (2.6)
  → per-subkey rescue (2.5) → save + conflicts log
```

## 4. Tradeoffs

- Rule-based facets (leaf keys + clause-split) over embedding similarity:
  deterministic, zero extra LLM, testable. Admits verbosity-gaming of the
  specificity proxy — accepted and documented.
- Union (not synthesis) for coexistence: longer fields possible; R5 cap (N=3)
  bounds it. No LLM compression step (cost + nondeterminism).
- Digest inputs (evidence + aliases) unchanged → stored digests stable; only
  previously-unresolved keys change output on next merge (one LLM round per
  affected canon, then stable).

## 5. Compatibility

- No state migration. Old chapters covered by vote-side backstop (2.1).
- Existing gold tests asserting byte-identical merge output WILL change where
  they encode the old buggy behavior (placeholder wins, empty pragmatics);
  implement.md enumerates the suites to update, not silence.
