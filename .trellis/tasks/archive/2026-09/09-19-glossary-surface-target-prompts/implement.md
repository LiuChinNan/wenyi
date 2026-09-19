# Implementation Plan

## Context to Load

- `.trellis/spec/backend/index.md`
- `.trellis/spec/backend/prompts-conventions.md`
- `.trellis/spec/backend/glossary-guidelines.md`
- `.trellis/spec/backend/review-pipeline.md`
- `japanese_fiction_honorific_prosody_parser_prompt.md`

## Steps

1. Inspect current prompt tests around `GLOSSARY_TARGET_BOUNDARY_POLICY`, glossary refine, review-agent guard, and render_glossary.
2. Update `GLOSSARY_TARGET_BOUNDARY_POLICY` in `trans_novel/agents/prompts.py`:
   - remove canonical identity＋fixed honorific rule as universal default;
   - define canonical lane vs surface-PK lane;
   - add `ＯＬさあん` positive surface target example;
   - state canonical identity creation is owned only by `understanding` / character merge;
   - keep hard bans on notes/brackets/source kana/role explanations.
3. Adjust translator/polisher/reviewer/review-agent/arbiter/fixer wording:
   - stop classifying all prosody/honorific-bearing target as pollution;
   - require consuming glossary note prosody evidence as context for `OL小姐～` / `OL小姐……`-style rendering;
   - align wording with `japanese_fiction_honorific_prosody_parser_prompt.md` instead of inventing a new parser taxonomy;
   - forbid canonical identity creation outside `understanding` / character merge.
4. Update existing tests if they assert old prompt wording; do not create new prompt-only unit test file.
5. Update `.trellis/spec/backend/prompts-conventions.md` §15 to mark old B-for-all `OL小姐` rule superseded by surface-target preservation.
6. Run targeted tests, then ruff.

## Validation Commands

```bash
uv run pytest tests/test_glossary.py tests/test_cli.py tests/test_review_agent.py tests/test_review_polish.py tests/test_translator.py
uv run ruff check .
```

If node names are too broad/slow, first inspect and run exact affected nodes, then run broader set before completion.

## Rollback Point

All behavior should be prompt/spec-only unless tests reveal a host-side guard rejecting `OL小姐～` / `OL小姐……`. If host-side changes become necessary, stop and revise design before coding.
