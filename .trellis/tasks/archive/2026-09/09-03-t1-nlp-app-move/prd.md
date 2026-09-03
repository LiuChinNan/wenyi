# T1: Mount nlp_app + move grep/fix to nlp domain

Parent: 09-02-glossary-manual-review-loop
Blocked by: None (can start immediately)

## What to build
Move the two occurrence-level commands out of the `glossary` domain into a new
`nlp` subcommand group, enforcing the domain iron rule: glossary = term-level,
nlp = occurrence-level. No occurrence command may remain under `glossary`.

- Create `nlp_app = typer.Typer(...)` in cli.py and mount via
  `app.add_typer(nlp_app, name="nlp", rich_help_panel="NLP 標注")`.
  Keep existing top-level nlp commands (prepare_nlp / review_nlp / fix_nlp /
  lexicon / apply_nlp / nlp_util) unchanged.
- `glossary grep` (cli.py:2663) → `nlp grep` (nlp_app.command("grep"));
  internal `nlp.grep.grep_term` unchanged. Delete glossary-domain grep.
- `glossary fix` (cli.py:2694) → `nlp fix-all` (nlp_app.command("fix-all"));
  internal `review_loop.fix_all` + grep + stdin select unchanged.
  Delete glossary-domain fix.

## Acceptance criteria
- [ ] `nlp grep <term> [--skip-reviewed/--all]` lists occurrences.
- [ ] `nlp fix-all <term> ...` runs the existing closed-loop.
- [ ] No `grep` / `fix` command remains under the `glossary` domain
      (verify command registry).
- [ ] `uv run ruff check .` + `uv run pytest -q -k "glossary or nlp"` green.
