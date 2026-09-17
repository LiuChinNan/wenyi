# Research: root-cause-kana-merge

- **Query**: Find root cause of `analysis.json::characters` kana/surface bugs in merge prompts; separate canonical readings from source-surface deixis.
- **Scope**: internal
- **Date**: 2026-09-17

## Findings

### Evidence Scope

Only inspected state evidence under `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/`, plus prompt/merge/analyzer host code named in request.

### State Result: Claim Is Partly Correct

`analysis.json` contains 18 final `characters` entries. Their `reading` values contain one katakana-bearing value and 18 hiragana-bearing values (the former also contains the hiragana honorific `さん`):

| JSON path | Current value | Evidence and classification |
|---|---|---|
| `characters[0].source` / `.reading` | `ＯＬさん` / `オーエルさん` | `analysis.json:13-16`; same string won reading plurality in merge diagnostics (`:2974-2983`). Katakana orthography and honorific are carried into the reading field. |
| `characters[11].source` / `.reading` | `与野莉々子` / `よの` | `analysis.json:473-476`. Vote inputs include full-name readings (`与野 りりこ`, `よの りりこ`) but truncated `よの` won 6 votes (`:3107-3119`). |
| `characters[13].source` / `.reading` | `柊木静音` / `ひいらぎさん` | `analysis.json:563-566`. Vote inputs contain `ひいらぎ しおん`, but source-surface-style `ひいらぎさん` won 4 votes (`:3312-3328`). |
| `characters[16].source` / `.reading` | `羽根田あやめ` / `はねだせんせい` | `analysis.json:722-725`. Source has literal kana `あやめ`; vote inputs contain `はねだ あやめ`, while title-bearing `はねだせんせい` won 4 votes (`:3822-3841`). |

Thus there is direct evidence of **reading-field surface contamination / incomplete-name selection**. Exact intended pronunciations for kanji-only portions cannot be proved from this state corpus alone where no furigana occurs; the demonstrable defect is selection of a source title (`さん`/`先生`) or a partial surface instead of a full canonical-name reading.

`アタシ` finding needs precision:

- Final `characters[*].pragmatics.deixis` has **zero** occurrences of `アタシ` and **three** of `あたし`: `ＯＬさん` (`analysis.json:19`), `与野莉々子` (`:479`), `柊木静音` (`:569`).
- All 21 `nlp/*.json` files have 201 literal `アタシ` and 162 literal `あたし` substrings. These are corpus totals, not speaker-attributed totals.
- Seven explicit NER surface records use `"surface": "アタシ"`: `nlp/ch3.nlp.json:67801`, `ch4:35720`, `ch5:29146`, `ch14:38021`, `ch17:8902,9112`, `ch19:17399`.
- For `与野莉々子`, diagnostics preserve nine distinct `アタシ` deixis candidate strings (`analysis.json:3147-3159`), but final resolved value says `あたし` and records reason `抽样` (`:3143-3162`). This proves source-surface substitution for this character; it is not evidence that katakana is globally absent from source.
- For `柊木静音`, the final `あたし` is supported by its diagnostic candidates (`analysis.json:3353-3373`) and NLP instances, e.g. `nlp/ch2.nlp.json:9377,9419`. It is not equivalent evidence of pollution.

### Concept Boundary

| Concept | Value shape evidenced by project | Correct preservation boundary |
|---|---|---|
| `reading` | Pronunciation metadata associated with canonical `source`; host labels it a name/reading adjudication output, not an observation (`trans_novel/agents/prompts.py:821-825`; `trans_novel/agents/analyzer.py:1340-1352`). | Canonical pronunciation representation. It must not inherit changing honorific, elongation, or other occurrence surface merely because those appear in chapter evidence. Corpus does not define a global hiragana-only rule; current glossary code explicitly documents readings may be katakana or hiragana (`trans_novel/glossary/lookup_names_ja.py:125`). |
| `pragmatics.deixis` | Source-language first-person and address-form evidence embedded in a target-language pragmatics description, e.g. `アタシ`/`あたし` candidates. Schema calls it `人稱與稱呼` and requires `target_voice` to be target-language executable while source markers may be evidence (`prompts.py:626`). | Source surface should remain quoted/preserved where it is evidence of person reference and stylistic choice. It must not be normalized to hiragana by a reading rule, nor turned into target text by target-boundary policy. |

The project itself separates canonical identity from surface: `prompts.py:83-89` says multiple surfaces attach to one canonical identity and must retain relationship/prosody function; `:92-101` restricts only `target`, explicitly calling aliases source-surface evidence. Neither statement applies that target restriction to `pragmatics.deixis`.

### Causal Chain

1. `_ANALYZER_ENTITY_FIELDS` declares `reading` only as `读音(可空)` (`prompts.py:618`) and has no instruction distinguishing canonical full-name pronunciation from occurrence surface/title. It also places `deixis` and target-language `target_voice` in the same `pragmatics` object (`:626`).
2. `MERGE_CHARACTER_SYSTEM` requires retained/consistent `target/reading` but gives no canonical-versus-surface rule (`prompts.py:750-752`).
3. `VOTE_MERGE_CHARACTER_SYSTEM` says target/reading do not vote and must retain existing/sampling/fallback values (`:821-825`). Its pragmatics rule instead uses majority -> sampling tie-break -> free judgement (`:821`, `:830`).
4. Host behavior implements that split. `vote_merge_character()` excludes `target` and `reading` from counts/resolution (`analyzer.py:1340-1352`) then preserves an already-known persisted target/reading over newly merged values (`pipeline/understanding.py:1505-1511`). Therefore a bad existing/sampling reading is sticky rather than corrected by later chapter evidence.
5. Host counts exact whole `pragmatics.deixis` strings, not normalized self-reference tokens (`analyzer.py:674-695`); a distinct text string contributes a separate one-vote candidate. `_resolve_votes()` uses sampling only for a tie (`:711-720`). `与野莉々子` result demonstrably took `抽样` (`analysis.json:3161-3162`) despite nine observed `アタシ` candidate strings (`:3147-3159`).
6. `VOTE_MERGE_TERM_SYSTEM` does vote `reading` as a term identity field (`prompts.py:875-882`; `analyzer.py:1475-1478`). `GLOSSARY_TARGET_BOUNDARY_POLICY` constrains `target` only (`prompts.py:95-101`), while `GLOSSARY_MERGE_SYSTEM` asks for an unconstrained merged `reading` (`:1177-1181`). `glossary/merge.py` passes plan reading to store (`:73-79`), but `store.merge_absorb()` only fills reading when canonical value is empty (`store.py:1121-1140`).

### Relevant Files

| File Path | Description |
|---|---|
| `trans_novel/agents/prompts.py:617-628` | Analyzer entity schema: unqualified reading and pragmatics fields. |
| `trans_novel/agents/prompts.py:745-759` | Character rich merge instructions. |
| `trans_novel/agents/prompts.py:818-840` | Character vote merge: non-voting reading and sampling tie-break for pragmatics. |
| `trans_novel/agents/prompts.py:873-892` | Term vote merge: reading participates in identity voting. |
| `trans_novel/agents/prompts.py:1174-1182` | Glossary merge schema: unconstrained merged reading. |
| `trans_novel/agents/analyzer.py:1340-1456` | Host implementation: reading excluded from character vote; pragmatics receives vote/rescue result. |
| `trans_novel/pipeline/understanding.py:1505-1511` | Existing character target/reading fill-only lock. |
| `trans_novel/glossary/merge.py:65-84` | Applies model merge plan to glossary store. |

### Adversarial Review: False-Fix Outcomes

| Candidate change | Why evidence shows it changes wrong boundary |
|---|---|
| Force every kana occurrence to hiragana | `アタシ` is observed NER source surface; project surface contract requires retaining surface-driven function (`prompts.py:83-89`). It would erase the contrast carried by katakana self-reference. |
| Apply glossary `target` boundary to source quotations in `deixis` | Boundary policy is explicitly target-only (`prompts.py:95-101`); dexis source markers are explicitly permitted as evidence in `target_voice` (`:626`). |
| Make source-surface title/honorific the canonical reading | State shows exact failure shape: `ひいらぎさん` and `はねだせんせい` won plurality even though canonical sources are `柊木静音` and `羽根田あやめ` (`analysis.json:563-566`, `:722-725`, `:3312-3328`, `:3833-3841`). |
| Treat sampling tie-break as a source-truth mechanism | `与野莉々子` selected sampling `あたし` (`analysis.json:3161-3162`) while its chapter candidates contain nine `アタシ` strings (`:3147-3159`). Sampling is defined as a tie-break, not an independent observed source. |
| Re-enable raw majority for character reading | Current host deliberately excludes character `reading` from voting (`analyzer.py:1340-1352`); existing evidence shows raw plurality selects partial/title readings. |

### Minimal Affected Patch Surface and Observable Checks

This section maps requested patch surface; no changes made.

1. **Prompt definition seam:** `trans_novel/agents/prompts.py`:
   - `_ANALYZER_ENTITY_FIELDS` (`:617-628`) is shared by analyzer, character merge, and vote-character output schemas.
   - `MERGE_CHARACTER_SYSTEM` (`:745-759`), `VOTE_MERGE_CHARACTER_SYSTEM` (`:818-840`), `VOTE_MERGE_TERM_SYSTEM` (`:873-892`), and `GLOSSARY_MERGE_SYSTEM` (`:1174-1182`) are all reading-producing/reading-reconciling prompt seams.
   - `GLOSSARY_TARGET_BOUNDARY_POLICY` (`:95-101`) is target-only; it is not a reading/deixis normalization seam.
2. **Host seam if deterministic enforcement is required:** character-reading preservation/selection lives at `analyzer.py:1340-1456` and persisted-value lock at `understanding.py:1505-1511`. Glossary fill-only behavior lives at `store.py:1121-1140`; application pass-through at `glossary/merge.py:73-79`.
3. **Acceptance observations on this state:**
   - Canonical character readings must not equal a chapter honorific/title surface where canonical source contains a different full identity: reject the observed shapes `ひいらぎさん` for `柊木静音`, `はねだせんせい` for `羽根田あやめ`.
   - Canonical full-name reading must not silently collapse to surname-only when full-name evidence is presented: detect `与野莉々子` / `よの` against diagnostics `:3107-3119`.
   - `pragmatics.deixis` must retain quoted `アタシ` for `与野莉々子` when source evidence uses that surface; it must not be altered by reading normalization.
   - `target` remains target-language canonical mapping; source-surface evidence stays outside it per `prompts.py:92-101`.
   - Per project rule, prompt-only changes receive no new dedicated unit-test file. Existing regression checks plus direct state inspection are required evidence.

## Caveats / Not Found

- No source furigana/authoritative name-reading table was found in the permitted state scope. Therefore exact kanji-name pronunciation corrections are not asserted as corpus-proven; title/partial-surface contamination is corpus-proven.
- `MERGE_CHARACTER_SYSTEM` appears available (`analyzer.py:1183-1241`), but current reduction calls `vote_merge_character()` (`understanding.py:1483-1489`). The final-state evidence therefore directly traces through vote merge/host persistence, not necessarily rich merge invocation in this run.
