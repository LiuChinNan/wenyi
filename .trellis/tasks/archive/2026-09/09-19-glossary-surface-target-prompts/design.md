# Design: Glossary Surface Target Prompts

## Problem Restatement

`ＯＬさあん` is not only `OL + さん`; it is an observed source surface where `さあん` carries vocal performance. Current prompts recognize that fact but still force target to plain `OL小姐`, losing the surface effect at the glossary boundary.

## First Principles

- Glossary source is the observed source lexical claim identity.
- If source itself is a surface-PK, target should represent the reusable translation of that surface, not an upstream canonical identity.
- Canonical identity creation is owned only by `understanding` / character merge. Glossary refine, translator, polisher, reviewer, review-agent, arbiter, and fixer may consume identity evidence but must not create or merge canonical identities.
- Translation/polish/review must not convert a surface target into a global identity law.

## Current Conflict

- `HONORIFIC_PROSODY_POLICY` says do not flatten speech performance.
- `japanese_fiction_honorific_prosody_parser_prompt.md` is the detailed source guide for PERSON/HONORIFIC/VOCATIVE/PROSODY/PRAGMATICS/EMOTION parsing and translation behavior.
- `GLOSSARY_TARGET_BOUNDARY_POLICY` says target is canonical identity/fixed lexical mapping and gives `ＯＬさあん→OL小姐`.
- Refine output follows boundary policy and loses `さあん` surface effect.

## Target Model

Replace “canonical identity＋fixed honorific mapping” with a two-lane model:

1. **Canonical lane**: only `understanding` / character merge may decide canonical identity. Other agents must not canonicalize source surfaces.
2. **Surface-PK lane**: glossary source containing observable vocative/prosody surface (`ＯＬさあん`, `くぅんっ`, `ちゃーん`) may store a surface target preserving that effect (`OL小姐～`, `OL小姐……`, etc.).
3. **Note-consumption lane**: note records why the surface exists (`さあん` = `さん` drag/prosody; `～` vs `……` target effect). Translator/polisher/reviewer/review-agent/arbiter/fixer must use that note as context for rendering/preserving surface effect, not treat it as inert metadata. Their prompt wording must follow `japanese_fiction_honorific_prosody_parser_prompt.md`, especially: preserve identity semantically, honorific relations pragmatically, prosody functionally, emotion contextually.

Prompt wording should say: choose one natural target surface from occurrence context; do not output alternatives as literal `A或B` target.

## Files Likely Affected

- `trans_novel/agents/prompts.py`
  - `GLOSSARY_TARGET_BOUNDARY_POLICY`
  - review/fixer/polisher/translator wording if any old pollution language treats all honorific/prosody target as bad
  - examples around glossary producer prompts
- `.trellis/spec/backend/prompts-conventions.md`
  - §15 old B-for-all rule must be marked superseded/updated, not silently contradicted.
- Potential tests in `tests/test_glossary.py`, `tests/test_review_agent.py`, `tests/test_cli.py` only if existing prompt substring assertions require update.

## Compatibility

- Existing DB entries remain untouched.
- Store validation unchanged: `OL小姐～` / `OL小姐……` should remain valid if within length and without forbidden source characters.
- Review consistency must not treat surface targets as cross-book canonical majority evidence.
- Review/fix/polish must consume glossary note prosody evidence to preserve context-appropriate surface rendering.
- Existing `HONORIFIC_PROSODY_POLICY` can be strengthened from `japanese_fiction_honorific_prosody_parser_prompt.md`; do not create a second contradictory policy block.

## Risks / Attack Review

- Risk: allowing prosody target could let garbage tone notes into target. Counter: wording must permit only surface punctuation/prosody renderings, still forbid notes, brackets, role explanations, source kana.
- Risk: reviewer reports terminology false positives when current translation naturally chooses `OL小姐……` but glossary has `OL小姐～`. Counter: review should treat prosody surface as functional target, and note should guide equivalent context rendering rather than byte-identical canonical law.
- Risk: prompt changes overfit `ＯＬさあん`. Counter: examples should cover general source-surface class, with `ＯＬさあん` as one concrete case.

## Verification Strategy

- Prompt render assertions / existing tests should prove old plain `OL小姐` example removed and new surface preservation example present.
- Fake/refiner unit or existing CLI refine test may assert a fake LLM returning `OL小姐～` is accepted and displayed.
- Existing review/polish/translator tests guard JSON contracts and no prompt schema break.
