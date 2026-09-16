# Research: nlp-fix no-db evidence

- **Query**: Current `nlp-fix` export/import and NER rendering semantics relevant to a render-only `--no-db` mode.
- **Scope**: internal
- **Date**: 2026-09-10

## Findings

### Files Found

| File Path | Description |
|---|---|
| `trans_novel/nlp/fix_io.py` | Pack import and cross-book candidate merge |
| `trans_novel/cli.py` | `nlp-fix export` and `nlp-fix import` commands |
| `trans_novel/nlp/apply.py` | X-NER render and chapter writes |
| `docs/usage.md` / `docs/zh/usage.md` | User-facing command contract |
| `.trellis/spec/backend/glossary-guidelines.md` | §15/§16 implementation contracts |

### Export/import and DB touch points

- `nlp-fix export` calls `export_candidates(..., filename="nlp_fix_pack.csv")`; command docs say source inputs are analysis files, glossary DB SSOT, and `nlp_dict.manual.json` idx (`cli.py:2472-2496`).
- Pack rows use fields `term,target,reading,type,subtype,gender,aliases,note,status,extra,alias_to,keep,idx` (`fix_io.py:35-50`). `parse_idx_list` parses `ch:seg:occ` into chapter/segment/occurrence dictionaries (`fix_io.py:53-72`). Export schema additionally includes computed `grep_count`; documentation defines it as whole-book source count (`glossary-guidelines.md:1921-1926`).
- Default `nlp-fix import`: creates `GlossaryStore`, then `import_pack` validates each row as manual, upserts glossary, writes keep state, replays nonempty `idx` into manual NER, then reruns NER rendering if any occurrence was applied (`cli.py:2543-2553`; `fix_io.py:75-128`). It touches glossary DB, manual dict, `ner_candidates.csv`, and chapters.
- `nlp-fix import --candidate` has existing DB-free semantics: it does not construct `GlossaryStore`; it NFKC+casefold-merges rows by `term` into target `glossary_candidates.csv` (`cli.py:2507-2517,2537-2541`; `fix_io.py:131-149`). Its writeback retains 13 fields, therefore discards `grep_count`; candidate mode documentation says occurrence `idx` and `grep_count` are ignored (`cli.py:2510`; `docs/usage.md:391-393`).

### NER render path and write behavior

- `nlp fix` always constructs `GlossaryStore`, calls `fix_all`, then closes it (`cli.py:2439-2469`). `fix_all` validates/upserts and `set_keep`; selected occurrences write `nlp_dict.manual.json` plus `ner_candidates.csv`; any nonempty `run_dir` triggers apply rerun (`review_loop.py:114-149,215-240,380-414`).
- `<X-NER>` emission occurs in `apply_manual_ner`: it loads manual NER entries, resolves each occurrence through sidecar token data, builds type/gender/extra/alias-to attributes, and writes escaped `<X-NER ...>surface</X-NER>` (`nlp/apply.py:20-31,65-110`). It full-rewrites every target chapter: hit segments receive `source_annotated`; all others are cleared; each chapter is saved (`nlp/apply.py:40-49,112-130`).
- Current `nlp fix` has no `--dry-run`, `--no-db`, or no-write option in its Typer signature (`cli.py:2312-2346`). Existing dry-run flags in `cli.py` belong to other glossary commands, not `nlp fix` (`cli.py:3158-3183`).
- User docs confirm `nlp fix` writes glossary DB, manual dict, reviewed candidate CSV, then rerenders `source_annotated` (`docs/usage.md:250-253`; `docs/zh/usage.md:229-232`). They define `apply-nlp` as source-preserving but chapter-writing full replacement (`docs/usage.md:257-260`; `docs/zh/usage.md:236-239`).
- §16 concerns prompt glossary injection fields: fields `nlp-fix` can write are `target/reading/type/type_secondary/gender/aliases/note/status/provenance`; `extra/alias_to` travel via X-NER/canonical side channels (`glossary-guidelines.md:1983-2011`).

## Verdict

**No existing render-only `nlp fix --no-db` mode.** Existing closest mode is `nlp-fix import --candidate`, which is DB-free but writes only `glossary_candidates.csv` and intentionally does not replay occurrences or render NER.

**Observed skip boundary for a DB-free render-only path**: DB construction plus `validate_term_claim`/`upsert_term`/`set_keep` are default-import DB operations (`fix_io.py:104-110`, `cli.py:2543-2548`). Rendering itself depends on manual NER entries and writes chapters (`nlp/apply.py:20-31,112-130`); occurrence replay additionally writes manual dict and reviewed CSV (`review_loop.py:380-393`).

**Cheapest proof**: run `nlp-fix import --candidate` against a disposable state copy and compare files: only `glossary_candidates.csv` is intended write target; default import documentation and code identify DB/manual/NER/chapter writes separately.

## Caveats / Not Found

- No command-level dry-run/no-write switch for `nlp fix` or `nlp-fix import` found in current CLI signature.
- “Render-only” has two possible meanings in current code: direct `apply-nlp` renders existing manual entries, while import with `idx` first creates/updates those entries. Code has no single no-DB flag selecting either meaning.
