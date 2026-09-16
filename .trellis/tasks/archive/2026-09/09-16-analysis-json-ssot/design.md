# Design — `analysis.json` as Character Identity SSOT

## First-principles problem

The system needs one authoritative character record per book that answers both identity questions (master name, aliases, conflicts) and generation questions (gender, reading, target, pragmatics, rich fields). Splitting identity into `canonical.json` and full records into `analysis.json` creates drift, duplicate merge logic, and manual fixes that do not repair the data actually injected into translation prompts.

## Evidence snapshot

- `trans_novel/pipeline/understanding.py:1219-1344` currently uses `canonical.json` as a de-alias gating layer before merging character/term evidence.
- `trans_novel/pipeline/understanding.py:1459-1483` writes final merged character records into `analysis.json`.
- `trans_novel/pipeline/translation.py:128-132` reads `analysis.json["characters"]` for translation pragmatics.
- `trans_novel/agents/prompts.py:1484-1490` only injects characters with non-empty pragmatics.
- `trans_novel/glossary/review_loop.py:157-164` and `:172-183` write `canonical.json` from `nlp-fix`.
- `trans_novel/glossary/review_loop.py:341-343` appends self-master source into aliases, causing self-alias pollution.
- `trans_novel/glossary/export.py:83-130` exports candidates from `canonical.json`, so candidate export must migrate to the new source.
- `trans_novel/cli.py:3752-3829` exposes `canonical list/edit`, so CLI surface needs rename, deprecation, or replacement.
- `research/canonical-json-origin.md:7-11` confirms `canonical.json` was introduced to fix raw spelling/alias fragmentation and cross-chapter field disagreement before majority-vote merge into `analysis.json`.
- `research/canonical-json-origin.md:63-70` lists invariants to preserve: manual wins, retryable fallback, digest stability, conflict retention, alias-triggered remerge, and speech-marker behavior.

## Geju judgment — clean target

**Thesis:** kill `canonical.json` as character identity SSOT. Character identity belongs inside each full `analysis.json.characters[]` record because downstream consumers need the full record, not a separate alias shell.

**Trap:** compatibility worship. `canonical.json` is persisted data and appears in tests/specs, but its public contract is internal state, not a user-facing file format. The real contract is stable commands and no alias loss.

**Clean target model:**

```json
{
  "characters": [
    {
      "source": "大海渡幸代",
      "target": "大海渡幸代",
      "reading": "...",
      "gender": "女",
      "aliases": ["大海渡女史", "大海渡幸代教授", "幸代", "大海渡教授", "大海渡"],
      "manual": true,
      "retryable": false,
      "conflicts": [],
      "pragmatics": {"tenor": "...", "deixis": "...", "stance": "...", "act": "...", "modality": "...", "register": "...", "target_voice": "..."},
      "... rich fields ...": "..."
    }
  ],
  "terms": ["unchanged term bible for now"],
  "term_canonical": {"optional/follow-up unless user requires term canonical removal"}
}
```

**Kill list:**

- Stop writing character identity to `canonical.json` from `nlp-fix`.
- Stop requiring `canonical.json` for character alias-to master registration.
- Stop placing character conflicts in `canonical.json["conflicts"]`; move character conflicts to the owning `analysis.json.characters[]` entry or `analysis.character_conflicts`.
- Replace `canonical list/edit` for characters with analysis-backed commands.

## Goudi judgment — landing slice

**Verdict:** validate first, then staged clean path. Full removal touches understanding, nlp-fix, export/import, CLI, tests, and specs. First proof must be a narrow character-only slice.

**Scope decision:** character-only first. Terms keep current canonical behavior because term identity intersects glossary.db target/reading/status, `term_conflicts`, and export/import semantics.

**Minimum viable proof:** implement an analysis-backed character identity helper and migrate `nlp-fix` PERSON/CHARACTER writes to it while keeping term canonical behavior unchanged until scope is decided.

**First proof point:**

1. Given `analysis.json` with `大海渡幸代`, `nlp-fix fix All.epub 幸代 --type PERSON --alias-to 大海渡幸代 --no-grep` updates only `analysis.json.characters[].aliases`, not `canonical.json`.
2. Re-running self-master registration does not add `大海渡幸代` to its own aliases.
3. `translate` still reads the updated full character record from `analysis.json`.

**Stop rule:** if term canonical removal is required in the same task, split into child tasks; character SSOT and term SSOT are different models and should not be collapsed in one implementation pass without separate acceptance.

## Proposed architecture

### New module seam

Add a backend helper, likely `trans_novel/analysis/characters.py` or `trans_novel/pipeline/character_identity.py`, owning pure functions:

- `load_character_index(analysis) -> dict[str, CharacterRecord]`
- `find_character_master(analysis, source_or_alias) -> str | None`
- `upsert_character_master(analysis, source, fields, manual=True) -> changed_analysis`
- `attach_character_alias(analysis, alias, master, fields, manual=True) -> changed_analysis`
- `merge_character_identity(analysis, evidence, aliases, manual=False) -> changed_analysis`
- `normalize_character_aliases(record) -> record` with invariant: aliases exclude `record["source"]`, empty aliases, duplicates, and control characters.

Keep these functions pure where possible; `RunStore.save_analysis()` remains persistence boundary.

### `nlp-fix` integration

- For PERSON/CHARACTER primary type:
  - `--canonical` / self-master writes or updates the master character record in `analysis.json`.
  - `--alias-to <master>` validates master in `analysis.json.characters` or creates only if policy permits.
  - selected occurrences still write manual NER and `ner_candidates.csv` as today.
  - glossary.db update remains as today for approved term/translation lookup.
- For non-character types:
  - keep current glossary/manual-NER behavior.
  - term canonical behavior remains open until product decision.

### Understanding merge migration

- Replace character canonical maps with maps built from `analysis.json.characters` (`source` + `aliases`).
- Character alias changes must still enter digest input so manual alias edits trigger re-merge of affected characters.
- Move character conflicts from `canonical.json["conflicts"]` to character-local conflicts or `analysis["character_conflicts"]`.
- Preserve digest invariants: stable rerun with unchanged evidence and aliases does zero LLM and produces byte-identical `analysis.json`.
- Preserve original bug fixes from `canonical.json`: collapse raw spellings into one character, vote cross-chapter identity-field disagreements, retain retryable fallback on LLM failure, and keep manual edits authoritative.

### Commands

Candidate replacements:

- `trans-novel character list <book>` — list master characters, aliases, manual, pragmatics availability.
- `trans-novel character edit <book> <source> --master <name> [--alias <a>]...` — analysis-backed reparent/alias edit.
- `trans-novel character merge <book>` — merge all character evidence into updated `analysis.json.characters` using current evidence + aliases.
- `trans-novel character rebuild <book>` — explicit “run the character part of understanding again” command. It loads existing chapter evidence from `character.json` and/or `chapters/ch*.json` `meta.chapter_analysis.characters`, runs the same character de-alias + majority-vote pipeline used by understanding, refreshes `analysis.json.characters`, and optionally writes a legacy `canonical.json.characters` projection for compatibility during migration.

Existing `canonical list/edit` can either be deprecated with warnings or repointed for terms only, depending on scope decision.

### Character rebuild command contract

First-principles purpose: repair the book-level character bible without rerunning the whole prepare/translate pipeline.

Input sources, in priority order:

1. Existing `character.json` per-chapter evidence if present.
2. `chapters/ch*.json` segment/chapter metadata containing `meta.chapter_analysis.characters`.
3. Existing `analysis.json.characters` as sampling seed / manual override source.
4. Existing `canonical.json.characters` only as a migration input, never as authority after rebuild.

Output:

- Authoritative: `analysis.json.characters`, `analysis.json.characters_digest`, and any character conflict state moved under `analysis.json`.
- Compatibility during migration: optional `canonical.json.characters` projection derived from `analysis.json.characters` (`source` as key, `aliases` from record, `manual/retryable` copied if present). Self-aliases must be excluded.
- No term mutation in character-only mode.

Validation:

- Stable rebuild with unchanged evidence produces zero LLM calls and byte-identical `analysis.json`.
- Alias/manual edits alter affected character digest and re-vote/remerge only affected characters.
- Missing chapter evidence falls back to current `analysis.json.characters` rather than clearing known full records.

## Compatibility and migration

- On first access, if `analysis.json.characters` lacks aliases/manual/conflict data but `canonical.json` exists, import character aliases into `analysis.json` deterministically.
- Import must remove self-aliases.
- Do not delete existing `canonical.json` automatically in the first proof; stop reading/writing it for characters first. Physical deletion can be a final cleanup after tests and migration pass.
- Export/import packs must derive character aliases from `analysis.json`, not `canonical.json`.
- The rebuild command may write legacy `canonical.json.characters` as a derived projection only to keep old export/import or inspection flows alive while callers migrate. This projection must not be read as character authority by new character code.

## Risks and countermeasures

- **Term identity ambiguity:** `canonical.json` currently covers terms too. Do not silently move terms unless user confirms scope.
- **LLM cost regression:** alias changes feed digest; ensure unchanged alias set hits existing digest.
- **Prompt regression:** pragmatics injection already reads `analysis.json`, so prompt path should improve once `analysis.json` is updated.
- **Spec drift:** existing `canonical-dealias.md` names `canonical.json` SSOT; this task must update specs after implementation.

## Validation strategy

- Unit tests for pure character identity helpers: self-alias exclusion, alias attach, reparent, migration from canonical shape.
- `nlp-fix` tests for PERSON alias writes into `analysis.json` and manual NER unchanged.
- Understanding merge tests for digest stability after migration.
- CLI tests for new character command.
- Full relevant checks: `uv run ruff check .` and targeted `uv run pytest tests/test_nlp_fix_canonical.py tests/test_evidence_merge.py tests/test_char_index.py` plus new tests.

## Blocking decision

Resolved: remove `canonical.json` from character identity first only. Terms stay on existing canonical behavior for this task.
