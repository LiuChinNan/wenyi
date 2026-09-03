# 01: Fix `nlp fix` to refresh metadata on existing entries

**What to build:** Re-running `nlp fix` with updated glossary metadata (type/subtype/gender/extra/alias_to) should refresh existing `manual_dict.ner` entries so the X-NER render SSOT stays in sync with the glossary. Currently, the existing-entry merge branch in `review_loop.py` only merges occurrences and leaves stale metadata, causing glossary and NER snapshot to drift.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Regression test: create entry with `PERSON`, re-run with `PERSON/FEMALE` + gender + extra + alias_to; assert `manual_dict.ner` and `source_annotated` reflect the updated metadata
- [ ] Fix `review_loop.py` existing-entry merge branch to refresh `label/type/subtype/gender/extra/alias_to` when provided
- [ ] `uv run pytest tests/test_glossary_review_loop.py` passes
- [ ] `uv run ruff check trans_novel/glossary/review_loop.py trans_novel/nlp/apply.py` passes
