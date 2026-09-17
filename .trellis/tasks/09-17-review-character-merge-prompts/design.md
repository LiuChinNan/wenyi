# Design: Review character analysis merge prompts

## Problem

Character rich fields are expected to be high-entropy merged descriptions, but current vote prompt and host logic disagree. Prompt tells LLM that rich/nested fields are part of MAJOR VOTING, while host vote data excludes all rich fields. This makes merge behavior dependent on cheap prompt evidence plus free-form LLM synthesis, with no deterministic high-entropy selection for the fields the user cares about.

## Boundaries

- Affected files likely live in `trans_novel/agents/prompts.py`, `trans_novel/agents/analyzer.py`, and tests around evidence merge.
- Corpus evidence source is only `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/*.json`.
- No glossary SSOT length rule changes.

## Candidate Bugs

1. **False rich voting claim**
   - `prompts.py:820-825` says vote counts include nested fields and rich fields should be structured by voting/conflicts.
   - `analyzer.py:617-619` explicitly skips rich leaves.
   - Result: LLM sees no rich `vote_counts` or `resolved` values despite prompt saying those exist.

2. **Rich fields have no deterministic high-entropy selector**
   - `_resolve_votes` only receives non-rich counts (`analyzer.py:651-689`).
   - `vote_merge_character` enforces identity fields and pragmatics only; rich fields use `_parse_rich_field(data.get(k), base.get(k))` (`analyzer.py:1315-1318`).
   - Fallback `evidence_base` uses `_prefer_known` with reverse argument order (`analyzer.py:1324-1325`), effectively keeping earlier known evidence instead of choosing high-entropy later evidence.

3. **Prompt schema collision: rich wrapper vs legacy field schema**
   - `_ANALYZER_ENTITY_FIELDS` describes many rich fields as strings or legacy nested objects (`prompts.py:621-627`).
   - `VOTE_MERGE_CHARACTER_SYSTEM` then asks rich fields to become `{sub_attrs, conflicts, evidence_refs}` wrappers (`prompts.py:825`).
   - Host accepts both, but prompt presents two incompatible schemas in one JSON example. This likely encourages model to output simple legacy strings or mix shapes.

## Minimal Fix Strategy

- Make host behavior match prompt, or prompt match host. Preferred: add deterministic rich support rather than weakening prompt, because user wants high-entropy values.
- Add a pure-Python rich evidence summarizer:
  - collect non-unknown leaf values for `_CHARACTER_RICH_FIELDS`;
  - rank by frequency, specificity/length, and source chapter coverage;
  - produce candidate summaries / conflict data for LLM prompt;
  - preserve all raw chapter evidence in prompt for synthesis.
- Update `VOTE_MERGE_CHARACTER_USER` to include an explicit `rich_candidates` block, not misleadingly overload `vote_counts`.
- Update `VOTE_MERGE_CHARACTER_SYSTEM` wording: identity/pragmatics use MAJOR VOTING; rich fields use facet-aware high-entropy synthesis from `rich_candidates` + chapter evidence, preserving conflicts.

## 2026-09-17 Amendment: target/reading not voted

- Character `target` / `reading` must not be decided by chapter-evidence majority vote.
- Rationale: these are curation/name-choice outputs, not independent observations. The intended correction loop is manual source selection via `nlp-fix fix` and reuse of glossary/refine-style correction, not statistical voting.
- Implementation implication: character vote counts and deterministic resolved fields should cover `gender` and `pragmatics.*` only. `target` / `reading` may be carried from existing/sampling/LLM fallback, but host must not make a majority-vote result authoritative for them.

## Verification

- Run targeted tests: `uv run pytest tests/test_evidence_merge.py tests/test_analyzer_whitelist.py`.
- Run a corpus diagnostic script over the specified state directory to compare before/after prompt inputs or rich candidate extraction; no whole-book paid LLM rerun required unless approved.
