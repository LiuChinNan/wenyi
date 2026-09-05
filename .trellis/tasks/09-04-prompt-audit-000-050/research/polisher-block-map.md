# Research: polisher-block-map

- **Query**: Eye-scan polisher, expand, and drill prompt blocks; identify per-call invariants, output-schema consumers, and protected equal-length/style-guide contracts.
- **Scope**: internal
- **Date**: 2026-09-04

## Findings

### Files Found

| File Path | Description |
|---|---|
| `trans_novel/agents/prompts.py:342-434` | `POLISHER`, `POLISHER_EXPAND`, and `POLISHER_DRILL` system/user templates. |
| `trans_novel/agents/polisher.py:349-535` | Mode-to-template selection, LLM call, `polished` consumer, indexed output validation. |
| `trans_novel/pipeline/polish.py:50-105` | Pipeline obtains style/glossary/source/target payload and declares same-topology rewrite. |
| `state/.../merged/llm_pairs_000.jsonl`–`llm_pairs_050.jsonl` | Requested sample range; no polisher-stage request located. |

### Code Patterns

#### Captured polisher-stage samples

No polisher-stage samples found in requested capture range. Searches over `llm_pairs_000.jsonl`–`llm_pairs_050.jsonl` for `【待润色`, `【待扩写`, `【待精简`, `"polished"`, `Polisher`, and `polisher` returned no matches. No range expansion was performed. `llm_pairs_000.jsonl:1` is an analysis-stage request, not a polisher request.

#### Ordered block inventory

**Standard-polish system (`POLISHER_SYSTEM`, `prompts.py:342-353`)**

1. Polish persona and no-semantic-change/no-add-delete objective — `343`.
2. Fluency, translationese, and uniform-voice scope; same-count/positional rule — `344`.
3. Style-guide/source-register adherence, including explicit-register boundary — `345-347`.
4. Glossary adherence and `$punct_rule` insertion — `348`.
5. Pragmatic/literary preservation plus `$pragmatic` / `$ja_pragmatic` insertions — `349-351`.
6. JSON-only `polished` indexed-object schema and exact `0..n-1` topology rule — `352`.

**Standard-polish user (`POLISHER_USER`, `prompts.py:355-368`)**

1. Rich style guide — `356-357`.
2. Glossary — `359-360`.
3. Target batch/count — `362-363`.
4. Optional numbered source context and corrective retry note — `365-366`.
5. Repeated JSON/index/topology instruction — `367`.

**Expand system/user (`POLISHER_EXPAND_SYSTEM`, `prompts.py:370-406`)**

1. Expansion persona and style/glossary-directed detail scope — `371-375`.
2. Style-register boundary and explicit style-dependent expansion constraints — `376-381`.
3. Preserve main meaning, narrative person, sequence logic, and existing information — `382`.
4. In-segment newline convention and no add/merge/split/exact-count rule — `383-384`.
5. Cross-paragraph sensory-variation rule — `385`.
6. Glossary/punctuation and pragmatic-preservation insertions — `386-389`.
7. `polished` indexed-object schema / equal-count instruction — `390`.
8. User payload repeats style, glossary, target/source, corrective note, and JSON instruction — `393-405`.

**Drill system/user (`POLISHER_DRILL_SYSTEM`, `prompts.py:408-434`)**

1. Drill persona and redundancy-removal scope — `409-410`.
2. Preserve source information, plot elements, relationships, and terminology — `411`.
3. Preserve meaning, person, sequence logic, tone, and paragraph structure — `412-413`.
4. In-segment newline convention, no whole-paragraph deletion/merge, exact count/order — `413`.
5. Glossary/punctuation and pragmatic-preservation insertions — `414-417`.
6. `polished` indexed-object schema / equal-count instruction — `418`.
7. User payload repeats style, glossary, target/source, corrective note, and JSON instruction — `421-433`.

#### Runtime render and consumer path

`Polisher._rewrite_once` chooses `polisher_system/user` for `mode == "polish"`, otherwise `polisher_<mode>_system/user` (`agents/polisher.py:363-370`). It supplies glossary, style, batch count, numbered targets, optional source context, and corrective note to the user template (`371-385`), then calls strong-tier JSON mode (`387-395`). Pipeline derives style from analysis, selects glossary scope, and obtains `targets`/`sources` from text segments before rewrite (`pipeline/polish.py:84-105`).

#### Zero per-call variance, excluding L1/L2 overlap

L1/L2 already cover shared persona/method-triplet, generic pragmatic, punctuation, and receipt considerations; those shared claims are omitted here. Mode-specific zero-per-call-variance blocks are:

- **Standard polish:** translationese/voice scope and style-register boundary (`prompts.py:344-347`), plus indexed `polished` response shape (`352`).
- **Expand:** permitted-detail categories, explicit-register handling, no-mainline-change requirement, newline/topology rule, anti-repetition rule, and `polished` shape (`371-385,390`).
- **Drill:** redundancy-cutting boundary, information-preservation, paragraph-structure/topology rule, and `polished` shape (`409-413,418`).

The system call receives only source/target language render arguments (`agents/polisher.py:370`). User headings are invariant, but their entire payload blocks have per-call substitutions (`371-385`), including `style`, glossary, target batch, source context, and corrective note.

#### Suspected single-call dummy schema values and consumer evidence

Literal example values `"第0段"`, `"第1段"`, and `"…"` in `polished` schema examples (`prompts.py:352,367,390,405,418,433`) are dummy **values** for one call, not output fields. Consumer only reads the `polished` key and `i`/`text` fields: `data.get("polished")` (`agents/polisher.py:405`), each item must be a dict with integer `i` and nonblank string `text` (`417-497`), and index set must exactly equal `0..n-1` (`498-514`). No consumer path references those literal example texts.

No dummy output field was found: `polished`, `i`, and `text` are all parsed and validated (`agents/polisher.py:405-514`).

#### DO-NOT-TOUCH polish contracts

- **Equal-length/index contract:** standard system requires unchanged count and positional mapping (`prompts.py:344,352`); user repeats exact indices `0..n-1` and prohibits add/delete/merge/reorder (`367`). Expand and drill encode equivalent exact-count/order constraints (`383-384,390,413,418,405,433`). Runtime rejects non-list output, invalid/duplicate/missing/out-of-range indices, and blank text (`agents/polisher.py:405-514`), then sorts accepted pairs by `i` (`515-516`).
- **Style-guide adherence:** standard system makes style guide and source register the governing register, including no inappropriate literary softening (`prompts.py:345-347`); expand applies style guide/register to added detail (`372,376-381`); every user template puts `【角色圣经（rich）】` first (`356-357,394-395,422-423`). Runtime passes pipeline-derived `style` into these user templates (`agents/polisher.py:371-385`; `pipeline/polish.py:84-88`).
- **Source-aware guard:** optional numbered source context is rendered as `【对应原文（供語域守恆參考）】` when sources exist (`agents/polisher.py:379-383`); standard/expand/drill user templates reserve its position directly before corrective text (`prompts.py:365-366,403-404,431-432`).

## Caveats / Not Found

- Requested `000`–`050` capture range contains no located polisher-stage calls, so 3–5 captured calls could not be hand-read. Search patterns and scope are recorded above.
- Task resolver previously returned no active task; report path follows explicit active-task path in dispatch context.
- No word-level edits or change proposals included.
