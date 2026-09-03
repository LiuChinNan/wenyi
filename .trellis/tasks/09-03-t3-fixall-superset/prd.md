# T3: Expand fix_all superset (fields + NER + alias dual-write)

Parent: 09-02-glossary-manual-review-loop
Blocked by: T1 (fix-all must be on nlp domain first)

## What to build
Expand `review_loop.fix_all` (review_loop.py:46) into the superset per
design.md + implement.md steps 4–7:

- Add params: `target` / `reading` / `aliases` / `status` / `provenance`
  (default human); gender quick flags handled at CLI layer
  (`--female`/`--male`/`--unknown`); `--idx <ch>/<seg>/<token>` single-anchor
  mode; `--to <surface>` (default=term) + `--tag`/`--label <label>` NER
  surface/label.
- Override semantics (step 5): provided fields override glossary db; unprovided
  preserved (partial override). After merge, read back FULL `GlossaryTerm` and
  pass to `_write_selected_occurrences`.
- Alias dual-write (step 6): `--alias_to X` → `upsert_canonical_alias`
  (canonical.json side-effect, reference-only) AND add alias surface into
  glossary.db `X` entry's `aliases` column (trusted source, store.py:291).
- Expand `_write_selected_occurrences` (review_loop.py:188, step 7): accept full
  `GlossaryTerm`, write ALL fields into manual dict ner + `ner_candidates.csv`
  (not just label+extra); support `--idx` single anchor (no grep).

Must pass through `validate_term_claim(writer="manual")` — never bypass.

## Acceptance criteria
- [ ] `nlp fix-all 大海渡女史 --alias-to 大海渡幸代` → glossary two rows keep=1;
      glossary.db `大海渡幸代.aliases` contains `大海渡女史`; canonical cluster
      contains 女史.
- [ ] Provided field overrides db; unprovided preserved (partial override);
      all fields written to annotation.
- [ ] `--idx` single-anchor mode annotates one occurrence.
- [ ] `uv run ruff check .` + `uv run pytest -q -k "glossary or nlp"` green;
      no `validate_term_*` bypass.
