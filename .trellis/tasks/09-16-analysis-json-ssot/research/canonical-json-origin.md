# Research: canonical.json origin and character SSOT migration

- **Query**: Why was canonical.json originally created, what bugs/problems did it fix, and which invariants must be preserved if characters move to analysis.json SSOT?
- **Scope**: internal
- **Date**: 2026-09-16

## Summary

`canonical.json` was introduced by task `08-21-canonical-dealias-majority-vote` as book-local, version-controlled SSOT for entity identity clusters, manual overrides, and character vote conflicts. It corrected raw-source-per-entry reconciliation: one real book had 25 character spellings for about eight people and field disagreement across chapters. Reconciliation de-aliases raw evidence first, then derives per-canonical digests and majority-votes merged bible entries into `analysis.json`.

It also became a shared sidecar for **both** character and term clusters, glossary alias synchronization, manual `canonical`/`alias-to` operations, and CSV export candidate collection. Thus character-only ownership transfer to `analysis.json` must retain the character map, manual/retryable/conflict state, and character-sensitive consumers while leaving term-side canonical behavior available where currently used.

## Origin tasks

| Task | Evidence | Recorded origin / follow-up |
|---|---|---|
| `08-21-chapter-bible-reconcile` | `.trellis/spec/backend/chapter-bible-reconcile.md:3-18` | Original accumulated book bible solved cross-chapter name drift and ensured next chapter's `known_context` received normalized names. `08-21-canonical-dealias-majority-vote` then replaced per-source merge semantics. |
| `08-21-canonical-dealias-majority-vote` | `prd.md:5-15`, `design.md:9-30` | Created canonical layer plus voting before book-scope reconciliation. Evidence: 25 raw character entries represented roughly eight people; same-source fields contradicted over chapters. |
| `08-23-urgent-voting-patch` | `.trellis/tasks/08-23-urgent-voting-patch/prd.md:6-17` | Corrected deterministic vote behavior: removed length-based “most informative” selection; unresolved ties go to LLM. Also made empty LLM JSON fall back instead of clearing known SSOT values. |
| `09-12-dialog-filter-reentry` | `.trellis/tasks/09-12-dialog-filter-reentry/prd.md:3-13` | Records downstream dependency: manual person canonical changes plus rerendered X-NER must propagate into dialog attribution; dialog fingerprint includes canonical content hash. |
| `09-10-nlp-fix-ore-brainstorm` | `.trellis/tasks/09-10-nlp-fix-ore-brainstorm/prd.md:10-14` | Documents speech-pronoun case (`俺`) and preservation of the three canonical alias gates even in no-DB flows. |

## Bugs fixed

### Raw spelling/alias fragmentation

- Before canonicalization, reconciliation grouped by raw `source`; no aliases field existed. Real-book evidence had `波多江/俺/波多江秀一/秀一`, plus other name/title variants, as distinct character entries (`08-21.../prd.md:9-10`).
- Resulting issue: later chapter `known_context` could receive drifted rather than one normalized identity. Original reconcile contract calls this out explicitly (`chapter-bible-reconcile.md:4, 58-60, 79-80`).
- De-aliasing before digest/vote collapses raw evidence into canonical clusters (`08-21.../design.md:15-29`; current `understanding.py:1341-1378`). Gold test proves 25 raw sources become five clusters (`tests/test_canonical_vote.py:500-556`).

### Cross-chapter field disagreement

- Real evidence included, for example, 与野 with five targets, three readings, and two genders across eight chapters; other named examples are recorded in `08-21.../prd.md:11`.
- Majority voting was introduced per identity field/value. Current deterministic chain is majority, sampling tie-break, then LLM for unresolved values (`understanding.py:1166-1170`; `analyzer.py:1094-1100`).
- Length as a proxy for information was removed after a concrete review finding: ties with no sampling now remain unresolved for LLM rather than selecting longest value (`08-23-urgent-voting-patch/prd.md:7-9`; regression `tests/test_canonical_vote.py:162-172`).

### LLM failure/empty-result loss

- Canonicalization failure creates self-clusters marked `retryable`, does not accept an LLM proposal, and is retried later (`understanding.py:1238-1284`; original contract `08-21.../design.md:84-93`).
- Character/term vote failure retains sampling and deterministic resolved values rather than interrupting processing (`analyzer.py:1123-1138, 1220-1225`; tests `tests/test_canonical_vote.py:291-329, 379-391`).
- Empty JSON was identified as clearing known values and changed to failure/fallback behavior (`08-23-urgent-voting-patch/prd.md:9`; test `tests/test_canonical_vote.py:313-329`).

### Glossary match and translation-loss hazard

- `terms_in` matches raw source plus aliases. Deleting rows merged into a canonical identity would lose source-text matching, including documented `柊木さん → 柊木小姐` case (`08-21.../prd.md:14-15, 44-46`; `design.md:66-69`).
- Synchronization therefore unions aliases onto existing canonical glossary rows but retains absorbed and independently translated rows; target disagreements enter `term_conflicts` rather than overwrite existing target (`understanding.py:1808-1884`; tests `tests/test_canonical_vote.py:644-701`).

## Current code anchors

| File path | Description |
|---|---|
| `trans_novel/pipeline/runstore.py:591-624,710-712` | `canonical.json` path plus atomic load/save; absent file returns `None`. |
| `trans_novel/pipeline/understanding.py:1123-1159` | Deterministic evidence digest and shared character/term raw-to-canonical map builder. |
| `trans_novel/pipeline/understanding.py:1161-1487` | Reconciliation: canonicalize gating, manual protection, retryable fallback, de-alias-before-digest, character conflict persistence, and `analysis.json` write. |
| `trans_novel/agents/analyzer.py:1008-1084` | Canonicalization prompt/input/output shape; optional speech-mark restriction. |
| `trans_novel/agents/analyzer.py:1086-1236` | Character and term vote merging with aliases; vote failure fallbacks. |
| `trans_novel/pipeline/understanding.py:1688-1787` | Term-specific reduction: multi-chapter term vote, single-chapter Python absorption, term digests. |
| `trans_novel/pipeline/understanding.py:1800-1888` | Deferred final glossary alias sync for both character and term canonical groups. |
| `trans_novel/pipeline/understanding.py:215-238` | Timing: final bible reconcile → final glossary seed → single alias-sync checkpoint. |
| `trans_novel/glossary/export.py:83-130,237-299` | Export reads both canonical groups and produces master/alias candidates; glossary DB has precedence. |
| `docs/zh/usage.md:338-396` | Manual canonical/alias operations and export/import sidecar behavior. |

### Invariants evidenced by current paths

- **Manual wins:** proposal application skips a matching existing `manual:true` cluster (`understanding.py:1286-1303`). Manual edit changes aliases; aliases are digest input, causing that cluster to remerge (`understanding.py:1353-1379`; `tests/test_canonical_vote.py:480-498`).
- **Retryable remains retryable until a later canonicalize attempt:** retryable masters participate in `needs_canonicalize`; failure writes their self-mapping with `retryable:true` (`understanding.py:1238-1284`).
- **Digest stability:** input JSON is sorted and compact (`understanding.py:1123-1126`); unchanged evidence/aliases skip merge and avoid save (`understanding.py:1396-1406`). Character test asserts zero calls and byte-identical result (`tests/test_canonical_vote.py:456-478`); term test asserts no revote (`:615-638`).
- **Conflict retention:** only conflicts belonging to characters remerged this pass are replaced; term-only changes retain historical character conflicts (`understanding.py:1442-1457`; `tests/test_canonical_vote.py:948-967`).
- **Manual move semantics:** CLI mapping changes move source from prior cluster and marks target manual (`tests/test_canonical_vote.py:767-804`).
- **Speech-mark behavior:** default off. When enabled, prompt says pronouns/honorific forms cannot be standalone canonical masters and may be aliases only with same-chapter evidence (`analyzer.py:1027-1036`; original requirement `08-21.../prd.md:48-53`). Sync skips speech-mark masters without deleting existing entries (`understanding.py:1813-1824,1851-1859`; tests `tests/test_canonical_vote.py:887-945`).

## Tests protecting behavior

| Test | Protected behavior |
|---|---|
| `tests/test_canonical_vote.py:73-90` | Atomic canonical round trip and missing-file fallback. |
| `tests/test_canonical_vote.py:138-200` | Majority, sampling tie-break, unresolved tie, and real 与野 conflict convergence. |
| `tests/test_canonical_vote.py:229-245,291-329,379-391` | Canonical/vote failure fallbacks retain known values. |
| `tests/test_canonical_vote.py:418-556` | Canonicalize triggers on unmapped values; digest stability; manual alias edit remerge; gold five clusters and character conflicts. |
| `tests/test_canonical_vote.py:583-638` | Multi-chapter term vote versus single-chapter absorption; term digest stability. |
| `tests/test_canonical_vote.py:644-701` | Glossary alias union, absorbed-row retention, independent translation retention, and target conflict log. |
| `tests/test_canonical_vote.py:707-731` | Rendered accumulated context includes canonical name/aliases and raw-evidence fallback. |
| `tests/test_canonical_vote.py:767-804,873-945,967+` | Manual move, speech-marker switch, and term-only run preserves character conflicts. |
| `tests/test_nlp_fix_canonical.py:583-590` | Same-book export/import replays alias effects but does not mutate/rebuild canonical sidecar. |

## Character vs term split

| Concern | Character-specific | Term-specific | Shared today |
|---|---|---|---|
| Canonical group | `characters`; character aliases become Bible entry aliases | `terms`; aliases become term entry aliases | `canonical.json` schema and `_build_canonical_maps` (`understanding.py:1129-1159`). |
| Merge | `vote_merge_character`, rich fields, character conflict records in canonical sidecar | `vote_merge_term` only when evidence spans at least two chapters; otherwise first-wins absorption | Pre-digest canonical grouping and LLM canonicalize proposal. |
| Conflict store | `canonical["conflicts"]` | Glossary `term_conflicts`; vote result itself is not persisted to canonical conflict list | Character and term canonical groups are passed to canonicalize together. |
| Glossary sync | Adds character canonical aliases only if canonical DB row exists | Uses merged term target; potential target conflict written to `term_conflicts` | Sync executes only after final glossary seed. |
| Speech marker | Prompt and sync apply principally to pronoun/honorific character master cases | Code applies `is_speech_mark` filter to term loop too | `drop_speech_marks` switch and helper are shared. |
| Import/export | Exports character masters/aliases as `PERSON` candidates | Exports term masters/aliases as `TERM` candidates | `_collect_from_canonical`; import preserves sidecar as book-local. |

Original requirement also states cross-domain `俺` stays a **term identity** while character side may only reference it as alias (`08-21.../prd.md:39-42`). This is an explicit boundary between character migration and term behavior.

## Migration implications

For a character-only move, behavior currently represented by `canonical.json["characters"]` has observable consumers/outputs:

1. `analysis.json["characters"]` must continue to contain canonical `source` plus `aliases`, and `analysis["characters_digest"]` must remain keyed by the same canonical names (`understanding.py:1459-1483`).
2. Character raw-to-canonical lookup must preserve master plus alias mapping and drive de-aliasing before evidence digest (`understanding.py:1129-1159,1341-1379`).
3. Character manual state, retryable state, and character conflicts need a preserved location because canonicalization gating/application reads `manual` and `retryable`, and conflict update reads/writes the canonical structure (`understanding.py:1238-1304,1442-1457`).
4. Alias changes must remain part of character digest input; otherwise manual alias/mapping edits no longer trigger affected-character remerge (`understanding.py:1353-1379`; test `tests/test_canonical_vote.py:480-498`).
5. `drop_speech_marks` behavior must remain applied to character canonicalization and character glossary sync (`analyzer.py:1027-1036`; `understanding.py:1819-1846`).
6. Final glossary timing remains reconcile → final seed → alias union. Reconcile deliberately does not synchronize aliases because master glossary rows may not exist until final seed (`understanding.py:1483-1487,215-238`).
7. Export must still obtain character canonical masters/aliases as `PERSON` candidates; current collector reads `canonical.json` directly (`glossary/export.py:83-130,259-279`).
8. `nlp-fix export/import` currently treats canonical data as a book-local sidecar: it replays DB aliases and NER `alias-to`, but import does not rebuild/mutate the sidecar (`docs/zh/usage.md:393-396`; `tests/test_nlp_fix_canonical.py:583-590`).
9. Term group and `term_conflicts` behavior remain separate: `_reduce_terms_v2`, term digest, canonical term group, and term glossary sync still consume the term map (`understanding.py:1382-1394,1688-1787,1847-1884`).

## Open risks

- **Known current data-shape caveat:** spec records actual `analysis.json["characters"]` empty `{}` entries when canonical index has more entries than chapter evidence. Root cause is canonical-only source materialization; `analysis.characters` is described as Bible entries whereas canonical index is a separate model (`chapter-bible-reconcile.md:231-247`).
- **Dialog dependency:** current dialog re-entry fingerprints canonical content hash. Its task design records that `analysis` character data can lag canonical state if only `--dialog` is run without `--reduce` (`.trellis/tasks/09-12-dialog-filter-reentry/design.md:44-47`).
- **Sidecar import contract:** moving characters out of the sidecar changes current export/import assertion only if import begins rebuilding the moved character representation; today test contract is that import leaves `canonical.json` unchanged (`tests/test_nlp_fix_canonical.py:583-590`).
- **Term coupling:** canonicalization accepts and returns character and term groups in one proposal (`analyzer.py:1008-1084`), and `_build_canonical_maps` handles both together (`understanding.py:1129-1159`). Character migration cannot assume those term paths disappear.
