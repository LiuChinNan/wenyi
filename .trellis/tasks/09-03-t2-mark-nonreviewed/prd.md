# T2: Add glossary mark-nonreviewed

Parent: 09-02-glossary-manual-review-loop
Blocked by: None (can start immediately)

## What to build
Add `glossary mark-nonreviewed` (term domain, NEW) binding
`store.mark_all_nonreviewed` (store.py:936, `UPDATE keep=0`), so the 5-step
flow can reset all terms to unreviewed before export.

## Acceptance criteria
- [ ] `glossary mark-nonreviewed <epub>` → all rows `keep=0`.
- [ ] Uses `_runstore_for` book-param contract (source file path).
- [ ] `uv run ruff check .` + `uv run pytest -q -k "glossary or nlp"` green.
