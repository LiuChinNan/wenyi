# Implement Plan

## Steps

1. Curate Trellis context for backend specs.
2. Start task after user approval.
3. Dispatch `trellis-implement` with active task path.
4. Implementation lane:
   - inspect `VOTE_MERGE_CHARACTER_*`, `_count_votes`, `_resolve_votes`, `vote_merge_character`;
   - add deterministic rich candidate extraction if needed;
   - update prompt wording to remove false MAJOR VOTING claim for rich fields or feed real rich candidates;
   - ensure character `target` / `reading` are not majority-voted; only `gender` + `pragmatics.*` use character vote counts;
   - add/update tests for deterministic non-prompt logic only.
5. Dispatch `trellis-check` for review/fix.
6. Run validation commands.
7. Run `trellis-update-spec` if new prompt/merge contract should be preserved.

## Validation Commands

- `uv run pytest tests/test_evidence_merge.py tests/test_analyzer_whitelist.py`
- `uv run ruff check trans_novel/agents/analyzer.py trans_novel/agents/prompts.py tests/test_evidence_merge.py`

## Rollback Points

- If rich deterministic candidate extraction expands scope too much, keep code unchanged and deliver bug report only.
- If tests reveal broad merge contract drift, revert logic changes and only correct prompt false claims.
