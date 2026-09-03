# T5: glossary import [--to-candidate]

Parent: 09-02-glossary-manual-review-loop
Blocked by: T4 (CSV format)

## What to build
Add `glossary import [--to-candidate]` (term domain, NEW): read CSV →
same-book default upsert db + re-apply NER per-occurrence via nlp-fix + db
update (reentrant, idx-aware); `--to-candidate` merges into target book's
`glossary_candidates.csv` only (no db / annotation touch).

## Acceptance criteria
- [ ] import same-book re-applies consistently (idempotent with fix-all).
- [ ] `--to-candidate` merges into another book's candidate CSV without
      touching db.
- [ ] `uv run ruff check .` + `uv run pytest -q -k "glossary or nlp"` green.
