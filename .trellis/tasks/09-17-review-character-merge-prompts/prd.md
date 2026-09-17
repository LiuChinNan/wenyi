# Review character analysis merge prompts

## Goal

Find concrete bugs in character analysis / character merge prompts and adjacent merge logic that explain why `analysis.json["characters"]` values are too simple and high-entropy chapter evidence is not reliably selected or preserved.

## Evidence Scope

- Use only current state files under `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/*.json` as corpus evidence.
- Review code paths that render or consume character analysis / merge prompts:
  - `trans_novel/agents/prompts.py:613-864`
  - `trans_novel/agents/analyzer.py:604-689`
  - `trans_novel/agents/analyzer.py:1243-1356`
  - `trans_novel/pipeline/understanding.py:1406-1514`

## Confirmed Facts

- Current target corpus has 18 final characters in `analysis.json`.
- `analysis.json["characters"]` contains many generic or placeholder-heavy rich leaves, e.g. `human` is `日本人` for 16/18 characters, `illustrate_reference.hair` is `未詳述` for 9/18, `illustrate_reference.skin` is `未詳述` for 11/18, and several `sexual_desire_and_arousal` leaves have `未詳述` as top value.
- Prompt `VOTE_MERGE_CHARACTER_SYSTEM` claims MAJOR VOTING over rich nested fields and asks for high-entropy rich merge (`prompts.py:818-830`).
- Host vote counter `_count_votes` skips every leaf whose top-level key is in `_RICH_FIELD_SET` (`analyzer.py:604-625`), so `human/age/note/sexual_*/illustrate_reference` never enter `vote_counts`, `resolved`, `unresolved`, or host conflict rows.
- `vote_merge_character` applies deterministic authority only to identity fields and `pragmatics`; rich fields are purely LLM output with parser fallback (`analyzer.py:1310-1356`).
- User clarified on 2026-09-17: character `target` / `reading` should not be voted. Name/reading correction should happen after manual source selection via `nlp-fix fix`, reusing glossary/refine-style correction, not chapter-evidence majority vote.

## Requirements

- Identify prompt/logic contradictions with file:line evidence.
- Verify each claimed bug against the latest state JSON corpus, not hypothetical failures.
- Propose minimal fixes limited to prompt wording and deterministic merge/vote behavior needed for high-entropy character values.
- Preserve LLM output protection rule: no length-based dropping of descriptive fields outside glossary SSOT keys.
- Do not use majority vote to decide character `target` / `reading`; existing/manual values are protected, and corrections are expected through `nlp-fix fix` + refinement flow.
- Do not edit unrelated pipeline behavior, glossary SSOT, or translation prompts.

## Acceptance Criteria

- [ ] Report lists each confirmed bug with code line anchors and corpus evidence.
- [ ] If implementation proceeds, character rich fields receive either deterministic high-entropy voting/union or prompt wording no longer falsely claims rich MAJOR VOTING.
- [ ] If implementation proceeds, tests or existing regression checks cover deterministic logic changes; no dedicated unit tests for prompt-only text changes.
- [ ] Validation includes targeted pytest for analyzer/understanding character merge behavior and a corpus diagnostic over the specified state directory.

## Out of Scope

- Re-running paid LLM calls on the whole book unless user explicitly asks.
- Changing source JSON by hand as a substitute for fixing prompts/merge logic.
- Broad refactor of book understanding pipeline.
