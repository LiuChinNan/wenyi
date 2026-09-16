# Implementation Plan — `analysis.json` Character SSOT

## Phase 0 — Planning gates

- [x] Resolve blocking decision: character-only first vs character+term canonical removal. Decision: character-only first.
- [x] Curate `implement.jsonl` and `check.jsonl` with backend specs.
- [x] Review `prd.md` + `design.md` with user before `task.py start`.

## Phase 1 — Pure helper layer

- [x] Add analysis-backed character identity helper module.
- [x] Implement pure normalization: no self-alias, no empty alias, deterministic order, no duplicates.
- [x] Implement migration import from old `canonical.json.characters` shape into `analysis.json.characters`.
- [x] Add deterministic tests for helper behavior.

## Phase 2 — `nlp-fix` integration

- [x] For PERSON/CHARACTER, route `--canonical` / `--alias-to` through analysis helper.
- [x] Preserve glossary.db update and manual NER writing.
- [x] Preserve `--no-db` sidecar/manual behavior where applicable.
- [x] Add tests proving `analysis.json` updates and manual NER remains intact.

## Phase 3 — Understanding merge integration

- [x] Build character canonical maps from `analysis.json.characters` aliases.
- [x] Move character conflict persistence out of `canonical.json`.
- [x] Preserve digest-hit zero-LLM/byte-identical behavior.
- [x] Preserve canonical-origin invariants documented in `research/canonical-json-origin.md`.
- [x] Add/update tests around `_finalize_bible` stability and alias-triggered remerge.

## Phase 4 — CLI and export/import

- [x] Add analysis-backed character list/edit/merge command(s).
- [x] Add `character rebuild` command that reruns the understanding-style character merge/vote over all available chapter evidence.
- [x] Support migration-mode legacy projection to `canonical.json.characters` if required by existing export/import or inspection flows; mark it derived, not authoritative.
- [x] Replace candidate export character alias source from `canonical.json` to `analysis.json`.
- [x] Decide fate of existing `canonical list/edit` based on scope decision: leave as legacy compatibility surface for migration; new character authority uses `character list/edit/merge/rebuild`.

## Phase 5 — Specs and validation

- [x] Update `.trellis/spec/backend/canonical-dealias.md` or replace with new analysis-SSOT spec section.
- [x] Update user docs for `nlp-fix` and new character commands.
- [x] Run targeted tests.
- [x] Run `uv run ruff check .`.
- [x] Run broader `uv run pytest` if targeted tests pass and runtime is acceptable.

## Rollback points

- After Phase 1: helper-only changes can be reverted without state migration effects.
- After Phase 2: if `nlp-fix` behavior regresses, restore canonical path and keep helper tests as pending design artifact.
- Do not delete existing `canonical.json` files until migration and command behavior are green.

## Validation commands

```bash
uv run pytest tests/test_nlp_fix_canonical.py tests/test_evidence_merge.py tests/test_char_index.py
uv run ruff check .
uv run pytest
```

## Non-goals for first implementation slice

- No dedicated prompt unit-test files.
- No glossary.db replacement.
- No term canonical removal unless user explicitly chooses same-task term migration.
- No length-based discard/truncation of `analysis.json` descriptive fields.
- No full prepare/translate rerun requirement for character bible rebuild.
