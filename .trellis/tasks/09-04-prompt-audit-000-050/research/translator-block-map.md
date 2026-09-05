# Research: translator-block-map

- **Query**: Eye-scan translator prompt block inventory; identify per-call invariants, output-schema dummy fields and alignment contracts.
- **Scope**: internal
- **Date**: 2026-09-04

## Findings

### Files Found

| File Path | Description |
|---|---|
| `trans_novel/agents/prompts.py:27-77` | `PUNCT_RULE`, `PRAGMATIC_FAITHFULNESS`, and `JA_PRAGMATIC` definitions. |
| `trans_novel/agents/prompts.py:101-151` | Translator system/user templates and JSON output examples. |
| `trans_novel/agents/prompts.py:1142-1167` | Default placeholder injection in `render()`. |
| `trans_novel/agents/translator.py:80-126` | Primary translator prompt rendering, call, parsed-key access, and alignment validation. |
| `trans_novel/agents/base.py:26-62` | `_ask_json` sends system/user messages and extracts requested dict key. |
| `state/.../merged/llm_pairs_049.jsonl:6-7` | Two captured translator calls. |
| `state/.../merged/llm_pairs_050.jsonl:1-2` | Two captured translator calls. |

### Code Patterns

#### Captured translator-stage samples (eye-scanned)

`llm_pairs_049.jsonl:6-7` and `llm_pairs_050.jsonl:1-2` each contain a two-message JSON-mode request. System message begins with translator persona and numbered rules 0-9; captured text includes rules 0-9, `PUNCT_RULE`, and `PRAGMATIC_FAITHFULNESS` content (for example `llm_pairs_050.jsonl:1`, char offset 1-2000). These calls are translator-shaped because they contain the `【待译...段落】` template/rules and `translations` output schema; source template is `trans_novel/agents/prompts.py:101-150`.

#### Ordered block inventory

**System (`TRANSLATOR_SYSTEM`, `prompts.py:101-126`)**

1. Translator persona and language-pair labels — `102`.
2. Rule 0: neutrality — `103`.
3. Rule 1: fidelity and preserve paragraph boundaries — `104`.
4. Rule 2: numbered-input / same-length / positional output mapping — `105-106`. **DO-NOT-TOUCH alignment contract.**
5. Rule 3: glossary subset and continuity — `107-109`.
6. Rule 4: book/chapter/prior-translation context and error categories — `110-112`.
7. Rule 5: annotation contexts treated as untrusted reference data; scoped by `applies_to` — `113-115`.
8. Rule 6: source-language guidance placeholder — `116-117`.
9. Rule 7: style-guide, voice, register — `118-120`.
10. Rule 8: punctuation placeholder — `121`; `PUNCT_RULE` definition `27-35`.
11. Rule 9: pragmatic-faithfulness heading, general pragmatic block, then Japanese-specific placeholder — `122-124`; general block `38-58`, Japanese-specific definition `61-77`.
12. Rule 10: JSON-only object example — `125`.

**Runtime system suffix (`agents/translator.py:88-91`)**

13. `NLP_ANNOTATION_RULE` appended unconditionally — `88-90`.
14. `INLINE_ANNOTATION_RULE` appended unconditionally — `88-91`.

**User (`TRANSLATOR_USER`, `prompts.py:128-151`)**

1. `【角色圣经（rich）】` / `$style` — `129-130`.
2. `【全书概览】` / `$book_synopsis` — `132-133`.
3. `【本章梗概】` / `$chapter_digest` — `135-136`.
4. `【专有名词对照表】` / `$glossary` — `138-139`.
5. `【段落专属注释参考】` / `$annotation_contexts`, followed by `$nlp_annotations` — `141-143`.
6. `【前文译文（最近）】` / `$context` — `144-145`.
7. `【待译$src_label段落】` with `$n`, `${n_minus_1}`, `$numbered_source` — `147-148`.
8. Final JSON request and exact-length requirement — `150`. **DO-NOT-TOUCH alignment contract.**

#### Zero per-call variance

For primary `agents/translator.py` calls, `system` is rendered with no per-batch payload arguments (`82-87`). Within one configured language pair, rules 0-5, 7-10 and their static text are therefore zero-per-call-variance (`prompts.py:103-115`, `118-126`). This includes `PUNCT_RULE` (`27-35`) and `PRAGMATIC_FAITHFULNESS` (`38-58`), injected through `render()` defaults (`1150-1151`).

`JA_PRAGMATIC` is defined at `61-77`, but current `render()` forces `ja_pragmatic` to `""` (`1152-1153`); it has zero per-call variance as an empty substitution, not as its defined rule text.

Primary translator also appends both annotation-rule texts every call (`agents/translator.py:88-91`), so those suffix blocks have zero per-call variance. User payload blocks have stable headings but their substituted content is supplied per batch (`agents/translator.py:92-112`); no whole user payload block is zero-per-call-variance.

#### Suspected single-call dummy output-schema values; consumer evidence

`TRANSLATOR_SYSTEM` JSON example contains `translations` with literal example values `"第0段译文"` and `"第1段译文"` (`prompts.py:125`). These are suspected single-call dummy **values** in the schema example, not consumer-visible output fields. `TRANSLATOR_USER` repeats only `{"translations":[...]}` (`150`).

Consumer evidence: primary translator requests key `"translations"` via `_ask_json` (`agents/translator.py:116`); `_ask_json` extracts `data[key]` when response is a dict (`agents/base.py:39-41`, `59-62`); translator then accepts only a list, validates its length against `n`, and validates non-empty string items (`agents/translator.py:119-124`). No consumer reference to the literal example values appears in these call/parse/validation paths.

#### Alignment/equal-length contracts

- **DO-NOT-TOUCH:** system rule 2 requires output length equal input count and index-by-index correspondence — `trans_novel/agents/prompts.py:105-106`.
- **DO-NOT-TOUCH:** user final instruction requires `translations` length exactly `$n` — `trans_novel/agents/prompts.py:150`.
- Runtime enforces list type, `len(items) == n`, and non-empty string entries — `trans_novel/agents/translator.py:119-124`.

## Caveats / Not Found

- Task runtime resolver returned no active task; report path follows explicit task path in request.
- Captured JSONL records are huge single-line JSON. Anchors above use file line and, where only visible prefix was needed, `char offset 1-2000` from Read output. No word-level changes assessed.
