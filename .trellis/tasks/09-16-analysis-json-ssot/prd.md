# Analysis JSON as canonical SSOT

## Goal

Make `analysis.json` the single source of truth for character identity, master names, aliases, and full character records. Remove `canonical.json` as an independent entity/alias authority so `nlp-fix`, `understand`, `translate`, speaker attribution, and character merge flows do not drift across two sidecars.

## Problem

- Today `canonical.json` stores master/alias clusters while `analysis.json` stores full character records and pragmatics. This creates two authorities for character identity.
- `nlp-fix fix --canonical` can write self-master aliases into `canonical.json`, e.g. key `大海渡幸代` has `aliases` containing `大海渡幸代` itself.
- `nlp-fix` currently updates glossary/canonical/manual-NER data but does not update `analysis.json`, so manual fixes do not repair missing `pragmatics` or full character JSON used downstream.
- Speaker/dialog pragmatics for `understand` / `translate` should come from the same character SSOT used by manual identity fixes.

## Confirmed Facts

- `state/.../analysis.json:152-201` contains full character JSON for `大海渡幸代`, but `pragmatics` seven fields are empty.
- `state/.../canonical.json:19-29` contains `大海渡幸代` as a master whose `aliases` list includes itself.
- `trans_novel/glossary/review_loop.py:157-164` writes canonical mappings during `nlp-fix fix --canonical/--alias-to`.
- `trans_novel/glossary/review_loop.py:341-343` appends `source` into `aliases` without excluding `source == canonical_name`.
- `trans_novel/agents/prompts.py:1484-1490` omits characters from pragmatics lock when all pragmatics fields are empty.
- `trans_novel/agents/translator.py:130`, `reviewer.py:91`, and `polisher.py:464` inject pragmatics locks from character records, not from `canonical.json`.

## Requirements

- R1. `analysis.json` is the sole persistent SSOT for character master names, aliases, gender, reading, target, pragmatics, and full character JSON.
- R2. `canonical.json` must be removed from the steady-state **character** identity write path. New code must not require it for character alias/master resolution.
- R3. `nlp-fix fix` must update `analysis.json` when it updates a PERSON/CHARACTER term, alias, canonical/master name, gender, reading, target, note, or selected manual NER evidence.
- R4. Self-master operations must never add the master/source value into its own alias list.
- R5. Add a command that merges all character evidence into an updated character JSON in `analysis.json`, replacing the current need to reconcile `canonical.json` + `analysis.json` separately.
- R6. `understand` / `translate` speaker attribution and pragmatics injection must read character full JSON from `analysis.json` as the authority.
- R7. Existing books with `canonical.json` must have a deterministic migration or compatibility path into `analysis.json` without silently losing aliases.
- R8. Prompt-only behavior changes must rely on existing regression tests; do not add dedicated prompt unit-test files.
- R9. Do not discard or truncate LLM-produced descriptive fields in `analysis.json` because of length.
- R10. This task is character-only first. Term canonical behavior remains available until a separate task explicitly migrates term identity.
- R11. Preserve canonical-origin invariants for characters: manual wins, retryable fallback, alias changes trigger re-merge, digest-hit is zero LLM / byte-identical, character conflicts are retained, speech-marker policy still applies, and final glossary alias sync timing remains after glossary seed.
- R12. Add an explicit rebuild command that re-runs the understanding-style character de-alias + majority-vote merge over all existing `chapters/ch*.json` / chapter analysis evidence and writes a refreshed character bible.
- R13. During migration, the rebuild command may emit/update legacy `canonical.json.characters` for compatibility, but `analysis.json.characters` remains the authoritative character record. Any `canonical.json` character output is a derived compatibility projection, not a second SSOT.

## Out of Scope

- Replacing `glossary.db` as the glossary/term database.
- Removing or redesigning term canonical behavior in this task.
- Rewriting unrelated glossary merge logic except where character identity resolution depends on `canonical.json`.
- Adding new dedicated prompt unit-test files.

## Acceptance Criteria

- [ ] Running `nlp-fix fix <book> <master> --type PERSON --female --canonical` or replacement syntax leaves `analysis.json` with no self-alias for that master.
- [ ] Running `nlp-fix fix <book> <alias> --type PERSON --female --alias-to <master>` updates `analysis.json` master aliases and keeps manual NER behavior intact.
- [ ] `canonical.json` is no longer required by `nlp-fix`, `understand`, or `translate` for character master/alias lookup.
- [ ] Existing state containing `canonical.json` can be migrated or read compatibly into `analysis.json` with alias coverage preserved.
- [ ] New merge command produces an updated `analysis.json` character list containing master records, aliases, and pragmatics/full character fields.
- [ ] New rebuild command can be run on an existing state directory and rebuild/vote all characters from chapter evidence without requiring full prepare/translate rerun.
- [ ] If legacy `canonical.json.characters` is written by the rebuild command, it is derivable from `analysis.json.characters`, excludes self-aliases, and does not become required by `understand` / `translate`.
- [ ] Existing relevant regression tests pass; new tests cover deterministic non-prompt logic such as self-alias prevention, analysis merge, and migration.

## Notes

- This is a complex architecture change. It requires `design.md`, `implement.md`, curated `implement.jsonl`, and curated `check.jsonl` before `task.py start`.
- First-principles framing: user needs one authoritative character record that downstream translation, speaker attribution, manual fixes, and merge tools can all consume without cross-file drift.
- Research artifact: `research/canonical-json-origin.md` records why `canonical.json` was created and what invariants must survive the character-only migration.
