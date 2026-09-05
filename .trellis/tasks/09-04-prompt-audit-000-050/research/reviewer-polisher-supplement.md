# Research: reviewer-polisher-supplement

- **Query**: Locate reviewer/polisher-stage captured calls at `llm_pairs_051.jsonl` and later; hand-read candidate captures and record only facts not already covered by reviewer/polisher block maps.
- **Scope**: internal
- **Date**: 2026-09-04

## Findings

### Files Found

| File Path | Description |
|---|---|
| `state/.../merged/` | Directory inventory contains `llm_pairs_051.jsonl` through `llm_pairs_192.jsonl` (directory listing offset 101, entries `100-192`; `051-099` are in initial listing). |
| `state/.../merged/llm_pairs_051.jsonl:1-3` | Hand-read sample: translator-shaped system prompt, three requests. |
| `state/.../merged/llm_pairs_100.jsonl:1` | Hand-read sample: translator-shaped system prompt. |
| `state/.../merged/llm_pairs_150.jsonl:1-3` | Hand-read samples: glossary extractor and glossary calibration/extractor prompts. |
| `state/.../merged/llm_pairs_192.jsonl:1` | Hand-read sample: title-translator prompt. |
| `.trellis/tasks/09-04-prompt-audit-000-050/research/reviewer-block-map.md` | Prior detailed reviewer template, schema-consumer, and contract inventory. |
| `.trellis/tasks/09-04-prompt-audit-000-050/research/polisher-block-map.md` | Prior detailed polisher/expand/drill template, schema-consumer, and contract inventory. |

### Code Patterns

#### Capture inventory and stage anchors

- `llm_pairs_051.jsonl:1-3` begins with translator persona and translator constraints such as numbered source paragraphs, equal-length target array, and `【专有名词对照表】`; it is translator-shaped (visible prefix, char offset `1-2000`).
- `llm_pairs_100.jsonl:1` has the same translator-shaped persona/numbered-source/equal-length content (visible prefix, char offset `1-2000`).
- `llm_pairs_150.jsonl:1` begins with `术语与称呼抽取器`; `:2` begins with `术语一致性校准器`; `:3` repeats extractor shape (visible prefixes, char offset `1-2000`).
- `llm_pairs_192.jsonl:1` begins with `标题翻译` and ends its visible system content with a `titles` array schema (visible prefix, char offset `1-2000`).

No hand-read candidate is reviewer- or polisher-stage. Searches across the requested merged capture directory for reviewer identifiers/headings `【逐段对照】`, `reviewed_segments`, `ReviewAgent`, `ReviewArbiter`, `ReviewFixer`; and polisher identifiers/headings `【待润色`, `【待扩写`, `【待精简`, `"polished"`, `Polisher`, returned no matches. Thus no 3–5 reviewer calls or 3–5 polisher calls can be supplied from this capture set.

#### Ordered block inventory

No new reviewer or polisher call template was captured. The canonical ordered block inventories remain:

- Reviewer/basic reviewer/evidence-agent/arbiter/fixer: `research/reviewer-block-map.md`, sections “Ordered block inventory” and “DO-NOT-TOUCH contracts”; source anchors `trans_novel/agents/prompts.py:153-340`.
- Polisher/expand/drill: `research/polisher-block-map.md`, sections “Ordered block inventory” and “DO-NOT-TOUCH polish contracts”; source anchors `trans_novel/agents/prompts.py:342-434`.

#### Single-call dummy schema fields and consumer evidence

No reviewer/polisher capture provides a new schema variant. Existing conclusion unchanged:

- Reviewer literal example values are not consumed as fields; basic reviewer, evidence-agent, arbiter, and fixer output keys are validated by `trans_novel/agents/reviewer.py:110-129`, `trans_novel/agents/review_loop.py:290-345,530-632,941-983`, and `trans_novel/agents/review_fixer.py:294-347`.
- Polisher literal `第0段`/`第1段`/`…` values are schema examples; `polished`, `i`, and `text` are consumed by `trans_novel/agents/polisher.py:405-514`.

#### DO-NOT-TOUCH contracts

No supplement-specific contract found. Existing contracts remain unchanged:

- Reviewer final receipt order/count/boolean validation: `trans_novel/agents/reviewer.py:112-122`; candidate verdict coverage: `trans_novel/agents/review_loop.py:533-632`; arbiter output restrictions: `941-972`; fixer exact receipt: `trans_novel/agents/review_fixer.py:294-347`.
- Polisher equal-length index-set validation: `trans_novel/agents/polisher.py:405-516`; style context reaches prompt render through `agents/polisher.py:371-385` and pipeline-derived style through `pipeline/polish.py:84-88`.

## Caveats / Not Found

- Requested reviewer/polisher captures were not located in `llm_pairs_051`–`192`; literal stage/template searches and four hand-read spread samples are documented above. No scope outside named merged directory was used.
- No word-level edits or change proposals included.
