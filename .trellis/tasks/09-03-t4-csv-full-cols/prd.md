# T4: CSV full columns + idx (export)

Parent: 09-02-glossary-manual-review-loop
Blocked by: None (can start immediately)

## What to build
Expand `export.export_candidates` (export.py:147) to emit full columns + idx:
`term,target,reading,type,subtype,gender,aliases,note,status,extra,alias_to,keep,idx`.
`idx` = occurrence anchor list (e.g. `0:12:3;0:15:1`) for import re-apply.

## Acceptance criteria
- [ ] CSV has all 13 columns; one row per uniqued surface; no position column
      besides `idx`.
- [ ] `idx` populated from manual_dict / grep where available.
- [ ] `uv run ruff check .` + `uv run pytest -q -k "glossary or nlp"` green.
