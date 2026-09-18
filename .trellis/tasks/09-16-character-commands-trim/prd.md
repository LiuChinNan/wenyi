# Character commands trim — keep merge only (v2 doctrine)

## Goal

Single role command after `nlp-fix fix` (X-NER/manual identity fixes):
run `character merge`, then `pipe_p2.sh`. No new commands, ever.
No 遷移期相容 language anywhere. SSOT split is final:
Character SSOT = `analysis.json`; Term SSOT = `glossary.db`;
`canonical.json` is merge logs only, never SSOT.

## Workflow (fixed, not to be extended)

1. New book: `pipe_p1.sh $BOOK` → `pipe_p2.sh $BOOK`.
2. Liked book: `./test.sh` runs `nlp-fix` commands, then
   `character merge`, then `pipe_p2.sh $BOOK`.

## Problem

- `character list` / `character edit` are unused. Master/alias fixes go through
  `nlp-fix fix --canonical` / `--alias-to`, not a second edit surface.
- `character rebuild` duplicates `merge` plus a `canonical.json.characters`
  projection write. Two names for one reduce + one file that looks like a
  second character authority. Per oracle review (verdict C): keep `merge` only.
- `canonical.json` is still described as SSOT in code/docs/spec. It is not.
  SSOT split: characters → `analysis.json`, terms → `glossary.db`.
  `canonical.json` stays on disk as merge logs only.

## Requirements

- R1. `character` CLI keeps exactly `merge`. `list`, `edit`, `rebuild`
  are removed (not deprecated, not hidden). `merge` is a thin alias over
  the existing reduce path (`Orchestrator.run_understanding(extract=False,
  dialog=False, reduce=True)`); no duplicated orchestration, no `--chapters`
  fake option (reduce ignores chapter scoping — oracle finding).
- R2. `merge` never reads or writes `canonical.json["characters"]` as
  authority. Character authority is `analysis.json` only. Term authority is
  `glossary.db` only. `canonical.json` is logs: existing files stay on disk,
  no auto-delete, no new character writes. (Whole-file byte-identical is NOT
  required: reduce may still touch term/log keys; the invariant is the
  `characters` key is untouched.)
- R3. Kill the silent one-time `canonical_characters_migrated` import and all
  遷移期相容 / legacy-projection language. No compat code paths, no compat
  docs. Old books re-merge from chapter evidence.
- R4. `nlp-fix fix` PERSON/CHARACTER behavior unchanged: writes `analysis.json`
  via `character_identity`, keeps glossary.db + manual NER writes. Document
  the precondition honestly: identity must land in `analysis.json` via
  `nlp-fix fix` first — reduced `merge` (extract off) does not re-read raw
  hand-edited X-NER.
- R5. No new commands, flags, or subcommands in this task. Ever.
- R6. `docs/usage.md` + `docs/zh/usage.md`: remove `character list/edit/rebuild`,
  all 遷移期相容 / legacy projection text, and every `canonical.json`-as-SSOT
  claim. Document only the fixed workflow above + the SSOT split.
- R7. `.trellis/spec/backend/canonical-dealias.md` §8: rewrite to merge-only +
  SSOT-split contract (analysis.json characters / glossary.db terms /
  canonical.json logs-only). Remove list/edit/rebuild/projection/compat text.
- R8. No dedicated prompt unit-test files (orchestration hard constraint).
  Deterministic CLI/identity regressions still updated in place.

## Out of Scope

- glossary.db schema or term-merge behavior changes.
- `pipe_p1.sh` / `pipe_p2.sh` / `test.sh` changes.
- Deleting existing `canonical.json` files.
- New character features of any kind.

## Acceptance Criteria

- [ ] `trans-novel character --help` shows only `merge`.
- [ ] `character list` / `character edit` / `character rebuild` return "no such command".
- [ ] `merge` on a state dir leaves `canonical.json["characters"]` structurally
  untouched (new/rewritten regression test asserts key-level invariance, not
  whole-file byte-identical).
- [ ] `merge` still refreshes `analysis.json` characters from chapter
  evidence (existing tests keep passing, projection/migration tests removed/rewritten).
- [ ] `docs/usage.md` + `docs/zh/usage.md` contain no `character list/edit/rebuild`,
  no 遷移期相容 / legacy projection text, no canonical-as-SSOT claim.
- [ ] `uv run ruff check trans_novel/ tests/` green; targeted pytest green.

## Notes

- Follow-up of `09-16-analysis-json-ssot` (archived). That task added list/edit
  + projection; this task deletes them per user verdict.
- Oracle review `ora-1` (verdict C, keep merge only) reconciled into this v2 PRD.
  Open risk accepted by user: old books relying on the silent import lose those
  aliases and re-merge from evidence.
