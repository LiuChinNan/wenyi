# Research: prompt block map (samples 000–002)

- **Query**: Eye-scan prompt blocks in `llm_pairs_000.jsonl` through `llm_pairs_002.jsonl`; identify fixed blocks, output fields with no observed downstream consumer, and translation-alignment/equal-length blocks.
- **Scope**: internal
- **Date**: 2026-09-04

## Findings

### Files Found

| File Path | Description |
|---|---|
| `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/merged/llm_pairs_000.jsonl` | One Analyzer call: sample-based book analysis. |
| `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/merged/llm_pairs_001.jsonl` | Two Analyzer calls: chapter-evidence extraction. |
| `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/merged/llm_pairs_002.jsonl` | Three Analyzer calls: canonical alias merge, then per-character rich-record majority merge. |

### Scope and anchors

- All six requests are `stage: "Analyzer"`: 000:1; 001:1–2; 002:1–3. No `Translator`, `Reviewer`, or `Polisher` stage label occurs in these three sample files. Therefore this sample set supports an Analyzer map only; it cannot establish those stages' prompt structures.
- Every JSONL record is physically one long line. Anchors below use `file:line` plus request ordinal in that line. `llm_pairs_000.jsonl:1` is about 66,105 display columns; 001 has two long records; 002 has three. Direct `Read` truncates these records; inspected tails include 001:1/2 and 002:1 canonical response.

### Analyzer block inventory

| Analyzer call shape | Prompt blocks, ordered by eye-scan | Evidence |
|---|---|---|
| Sample book analysis | Persona → method phrase → terminology instructions → 26-type whitelist + TERM-last-resort rule → JSON schema for book style, character rich records, and terms → target-language hard rules → bilingual prose rules → three Japanese samples. | 000:1 |
| Per-chapter evidence extraction | Persona → method phrase → four work instructions (present characters, decision-needed terms, relative style note, six absolute style keys) → terminology instructions → 26-type whitelist → bilingual rules → JSON schema (characters, terms, style keys) → target-language hard rules → book style baseline + accumulated names/terms + chapter source. | 001:1–2 |
| Canonical alias merge | Persona → method phrase → five canonical/alias rules → compact `{characters, terms}` alias-only JSON schema → book-style baseline plus rich records and current mappings. | 002:1 |
| Rich character majority merge | Persona → voting/collision rules → bilingual rules → full rich character JSON schema plus `conflicts` → target-language hard rules → canonical + aliases + book baseline + sampled record + per-chapter evidence + vote table + deterministic result + free-decision field list. | 002:2–3 |

### Repeated blocks with zero per-call variance in observed calls

| Block | Observed repeat scope | Description / anchor |
|---|---|---|
| Long expert persona | All sampled Analyzer request families | Same role stack starts “你是精通日文與台灣繁體中文與Sexual Script Theory…” in 000:1, 001:1–2, and 002:1–3. No call-specific input occurs inside initial persona sentence. |
| Method triplet | Sample analysis, chapter extraction, canonical merge | Exact phrase `第一性原則、對抗性審查、思維鍊推理` in 000:1, 001:1–2, 002:1. Rich-majority merge instead begins with `MAJOR VOTING`; its request does not contain this triplet. |
| 26-type whitelist and TERM fallback | Sample analysis and per-chapter extraction | Same classifications from `PERSON` through `TERM`, then most-specific / no-catch-all policy: 000:1; 001:1–2. It is not present in 002 alias-only or character-vote prompts. |
| Target hard rules (`ja->zh`) | Sample analysis, chapter extraction, rich majority merge | Same no-kana / no-`々` / no-Japanese-parenthesis target constraints: 000:1; 001:1–2; 002:2–3. Canonical alias call 002:1 has no target field and omits it. |
| Bilingual prose policy | All Analyzer request families | Same restrictions limiting Japanese prose to `source`/`reading`: 000:1; 001:1–2; 002:1–3. |
| Full book-style baseline | All downstream calls shown | `genre`, rating, voice, narration, pacing, register, dialogue, rhetoric, style instruction, and character list recur as an input reference in 001:1–2 and 002:1–3. The exact content is book-level, not per-call chapter data. |

### Requested fields whose downstream use is not observed in this sample

This is an observation boundary, not a claim that fields are globally unused. “No observed consumer” means later requests in 001–002 do not name or pass the field as a distinct field.

| Field / group | Where requested | Downstream observation in these samples |
|---|---|---|
| `style_guide` (3–6 translator-facing points) | Sample-analysis output schema, 000:1 | Subsequent prompts receive a rendered book baseline and a short `語域指令`, but no separately named `style_guide` field appears in 001:1–2 or 002:1–3. One-call output field with no distinct downstream field observed. |
| `content_rating`, `genre` | Sample-analysis output schema, 000:1 | Both values reappear in rendered `全书风格基准` inputs in 001:1–2 and 002:1–3. Thus not candidates for “no observed downstream use.” |
| Rich record fields (`human`, `age`, sexual-cue fields, `sexual_desire_and_arousal`, `illustrate_reference`, `note`) | 000:1 and 001:1–2 | Explicitly supplied to rich majority merge in 002:2–3; this sample shows downstream use. |
| `style_note` and six absolute style keys | 001:1–2 | 001 instructs that six absolute keys feed book-level voting; the sampled later 002 requests use the already-rendered book baseline, but no vote payload for style fields is present. Direct downstream consumer is not visible here. |
| `type_secondary` | Term schemas in 000:1 and 001:1–2 | Canonical alias output in 002:1 returns only canonical names and aliases. No separate downstream field use is visible in this three-file window. |

### Blocks carrying translation alignment / equal-length contract

No Translator-stage request exists in 000–002, so no equal-length translation-output schema can be mapped from these files. The Analyzer blocks that demonstrably feed later translation consistency are:

| Block | Observed function / handoff | Evidence |
|---|---|---|
| `terms` source/target/reading/type/note schema | Establishes translation mapping inputs; chapter prompt says inclusion test is whether a translator must make a decision, and requires target/type/note. | 001:1–2 |
| Existing accumulated characters and terms | Passed as a consistency reference; chapter prompt says it is for translation name/reading/note consistency while prohibiting its use to invent chapter appearances. | 001:1–2 |
| Chapter actual-presence constraint | Preserves source-token identity used by later de-duplication/canonicalization; explicitly requires one literal token and rejects aliases joined with brackets, slashes, or spaces. | 001:1–2 |
| Canonical + aliases merge | Consolidates variant source forms into one canonical name/term; 002:1 response maps `波多江`←`秀一`, `柊木`←`柊木さん`, and `全裸`←`全裸生活`. | 002:1; inspected response tail of 002:1 |
| Book baseline + role voice information | Re-supplied to chapter extraction and rich merge; it carries names, speech habits, register, narration and style traits. | 001:1–2; 002:1–3 |
| Target-language hard rules + bilingual prose policy | Constrains target mappings and descriptive fields to Taiwanese Traditional Chinese. | 000:1; 001:1–2; 002:2–3 |

## Caveats / Not Found

- `Translator`, `Reviewer`, and `Polisher` prompts are **not found** in provided files 000–002. Their block maps, repeated text, schemas, and any explicit equal-length array contract cannot be evidenced from this sample.
- No request in these files uses an explicit “translator/reviewer/polisher” label; six `stage` occurrences resolve only to `Analyzer`.
- Claims above identify blocks and data flow only. They do not assess whether any block should be retained, removed, or changed.
