# Research: ore dual-speaker evidence

- **Query**: Can `俺` carry two speaker-specific meanings through glossary and `nlp fix`?
- **Scope**: internal
- **Date**: 2026-09-10

## Findings

### Term identity and conflict semantics

| File Path | Description |
|---|---|
| `trans_novel/glossary/store.py` | SQLite glossary model and upsert behavior |
| `trans_novel/glossary/review_loop.py` | `nlp fix` term/occurrence write path |
| `trans_novel/cli.py` | CLI selection and `--idx` behavior |

- `glossary.source` is SQLite `TEXT PRIMARY KEY`; source is unique (`trans_novel/glossary/store.py:298-311`). Two DB rows whose source is both `俺` cannot coexist.
- Normal `upsert_term`: same source + differing target preserves existing target, adds `term_conflicts` record, sets existing row `status='conflict'`, returns `conflict` (`store.py:767-791,909-930`). Same target merges aliases and selectively fills metadata (`store.py:886-908`).
- `manual=True` instead overwrites existing term target, reading, type, subtype, gender, aliases, note, status, provenance; returns `replaced`, does not create conflict (`store.py:830-852`). `nlp fix` calls this manual branch (`review_loop.py:114-119`). `keep` is separately stored by `set_keep`; `fix_all` marks term kept and also marks canonical kept for `alias_to` (`review_loop.py:117-130`).
- `alias_to` writes a canonical relationship only if alias has no control character, differs from canonical, and canonical exists in `canonical.json`; it also removes alias from other canonical clusters (`review_loop.py:160-212`). It does not create a second glossary source identity.
- `俺` is in `_SPEECH_PRONOUNS_RAW`; automatic extractor/refiner writers reject speech markers, while manual validation path is not covered by that writer-specific rejection (`store.py:382-415,734-765`).

### Occurrence and speaker evidence

- `nlp fix` selects occurrence coordinates `{chapter, segment, occurrence}` from grep, or accepts one `--idx ch/seg/occ` after NLP-sidecar anchor validation (`cli.py:2312-2459`). No speaker option or speaker lookup appears in this command.
- Selected coordinates become manual NER occurrences; entry identity is tokens plus optional surface offset, and renderer locates text by sidecar tokens, source, surface, and occurrence number (`review_loop.py:215-240,275-358`; `nlp/apply.py:65-110`). Speaker is not part of these keys.
- State records speaker attribution in segment metadata. Real `俺` samples:
  - `ch11.json:860-872`: `「…俺が興奮するのは、二次元のエロイラストだけだ」`, `meta.speaker="龍田川"`, confidence `0.95`, status `auto`.
  - `ch11.json:725-738`: source includes `俺が勃起…`; its metadata says `speaker="龍田川"`, even though passage is narrated from the protagonist. This is direct evidence speaker metadata can be unreliable for non-dialogue attribution.
  - `ch11.json:1073-1084`: `俺はオタクではない…`, unlabelled narrative; nearby dialogue has `speaker="波多江"` at `ch11.json:1042-1056`.
  - `ch11.json:842-856`: dialogue `「お前、すごいな…」` has `speaker="波多江"`; this particular utterance does not contain `俺`.

### Candidate CSV cluster

- `state/..._All/glossary_candidates.csv:2` has `俺 → 波多江`, aliases including `俺|波多江くん|波多江秀一|秀一|秀一くん`, `status=conflict`, `alias_to=波多江`, `grep_count=1869`.
- Lines `9`, `19`, `30`, and `38` are the matching `波多江`, `波多江くん`, `秀一`, `秀一くん` rows pointing to the same protagonist target/alias cluster. `龍田川` remains independent at line `31`.
- Export contract is one normalized surface per row; `idx` is occurrence anchors and `grep_count` is whole-source count (`.trellis/spec/backend/glossary-guidelines.md:1921-1926`). Thus duplicate `俺` rows are not represented by CSV’s intended term key model.

## Verdict

**Impossible in current glossary/NLP identity model**: two `俺` glossary rows cannot coexist because source is primary key; a second target either produces a conflict (normal path) or replaces first row (manual path). `nlp fix` anchors occurrences, but carries no speaker discriminator into term identity or render metadata.

**Cheapest proof**: invoke `GlossaryStore.upsert_term` twice with `source="俺"` and distinct targets on a disposable DB; inspect one `glossary` row plus one `term_conflicts` row. Then inspect generated manual NER entry: its occurrence objects contain only chapter/segment/occurrence, not speaker (`review_loop.py:277-279,360-378`).

## Caveats / Not Found

- No direct source segment found that simultaneously contains `俺` and has `meta.speaker="波多江"`; source data does contain many `speaker="波多江"` entries and unlabelled first-person narration. The positive `龍田川` sample is present, but one non-dialogue assignment is demonstrably suspect.
