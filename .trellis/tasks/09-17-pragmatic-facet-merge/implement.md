# Implement: facet-aware character merge

> Ordered checklist. Validation commands + review gates + rollback points.

## Steps

1. **Absence + funnel + prompts**
   - Placeholder set + clause-strip helper (`analyzer.py`, near
     `_is_unknown_value`); `_count_votes` honors it; sampling tie-break
     rejects absence values (closes 与野→未詳述).
   - Ingest funnel: residual variants → 不明; compounds keep real segments.
   - Prompt wording: unknown → 不明 (evidence extraction + vote_merge).
   - Pure-function unit tests (no prompt test files): absence set,
     clause-strip, funnel mapping.
2. **Union + cap (2.4)**
   - Clause split/dedup/specificity/top-3/`並存` reason in the vote path.
   - Tests: synthetic tie (E CUP beats 巨乳; multi-clause union capped,
     deterministic order).
3. **Rescue (2.5)**
   - Per-subkey evidence/union fallback in `vote_merge_character` when LLM
     returns empty/unknown.
   - Test with fake LLM returning empty pragmatics + rich evidence
     (大海渡幸代 pattern: 7 keys filled, placeholder excluded).
4. **Regression sweep**
   - Update gold tests encoding old behavior ONLY where the new contract
     intentionally changes output (`test_canonical_vote.py`,
     `test_chapter_bible_reconcile.py`, identity/cli suites); keep
     digest-stability tests (unchanged evidence → byte-identical).
   - No real-book LLM merge required; fixture-level runs only.
5. **Docs/spec**
   - `canonical-dealias.md` §8.x: absence set + union policy + rescue rule.
   - `prompts-conventions.md` pragmatics section: 不明-only wording rule.

## Validation

- `uv run ruff check trans_novel/ tests/`
- Targeted: `test_canonical_vote.py`, `test_chapter_bible_reconcile.py`,
  `test_character_identity.py`, `test_nlp_fix_canonical.py`,
  `test_character_cli.py`
- Full `uv run pytest` before commit; pre-existing failures re-verified via
  `git stash` (same protocol as 3b80b4b).

## Review gates

- `trellis-check` after implement; `trellis-update-spec` confirmatory.
- Rollback: any step red → fix forward in same lane; digest-stability
  breakage → stop, return to design (union must not perturb digests).

## Rollback points

- Each numbered step independently revertible (pure fns → vote path →
  rescue → tests → docs).
