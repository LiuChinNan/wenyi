# Research: reviewer-block-map

- **Query**: Eye-scan reviewer prompts and captured reviewer-stage JSONL records; map ordered system/user blocks, invariant text, output-schema consumers, and protected receipt/verdict contracts.
- **Scope**: internal
- **Date**: 2026-09-04

## Findings

### Files Found

| File Path | Description |
|---|---|
| `trans_novel/agents/prompts.py:153-340` | Basic reviewer, evidence-agent, arbiter, and fixer system/user templates. |
| `trans_novel/agents/reviewer.py:56-130` | Basic reviewer render/call path and completion-footer plus issue validation. |
| `trans_novel/agents/review_loop.py:250-391` | Shared evidence-loop action/complete/request consumer. |
| `trans_novel/agents/review_loop.py:461-641` | Evidence-agent candidate-ID creation and final verdict/new-issue consumer. |
| `trans_novel/agents/review_loop.py:925-996` | Arbiter render/call and final-result consumer. |
| `trans_novel/agents/review_fixer.py:20-26,210-348` | Fixer render/call and exact provisional-patch output contract. |
| `state/.../merged/llm_pairs_000.jsonl` through `llm_pairs_050.jsonl` | Requested capture range; no reviewer-stage record located. |

### Code Patterns

#### Captured reviewer-stage samples

No reviewer-stage records found in requested `llm_pairs_000.jsonl`–`llm_pairs_050.jsonl` range. Literal searches for reviewer template headings (`【逐段对照】`, `【当前审校块】`, `【待仲裁冲突组】`, `【待修订段落】`), receipt key `reviewed_segments`, and stage/class labels (`Reviewer`, `ReviewAgent`, `ReviewFixer`, `ReviewArbiter`) returned no matches. `llm_pairs_000.jsonl:1` is an analysis-stage request, not a reviewer request.

#### Ordered block inventory

**Basic reviewer system (`REVIEWER_SYSTEM`, `prompts.py:153-169`)**

1. Persona, comparison task, and problem taxonomy — `154-160`.
2. Material-error-only / conservative reporting threshold and direct-suggestion requirement — `161-162`.
3. Pragmatic/literary-loss check plus `$pragmatic` and `$ja_pragmatic` insertions — `163-165`.
4. Whole-batch completion rule and JSON `issues` schema with final receipt — `166-168`.

**Basic reviewer user (`REVIEWER_USER`, `prompts.py:171-180`)**

1. Glossary heading and `$glossary` — `172-173`.
2. Pair heading, `$n`, and `$pairs` — `175-176`.
3. Final full-batch JSON/ordered receipt instruction — `178-179`.

**Evidence-agent system (`REVIEW_AGENT_SYSTEM`, `prompts.py:198-239`)**

1. Persona; candidate verification; no unobserved-context assumption — `199-200`.
2. Glossary/shadow revisions are evidence, not truth; baseline-preservation rule — `201-202`.
3. `$review_evidence_tools` insertion — `204`; static tool definitions are `182-196`.
4. Pragmatic/literary check and language-specific insertions — `206-208`.
5. Evidence-request action JSON, per-turn request cap, and maximum evidence rounds — `210-215`.
6. Final-decision JSON schema: candidate verdicts, consistency records, evidence refs, and `new_issues` — `217-233`.
7. Candidate coverage, chunk boundary, empty-consistency, evidence-reference restrictions — `235-238`.

**Evidence-agent user (`REVIEW_AGENT_USER`, `prompts.py:241-254`)**

1. Current-block chapter/range and pair payload — `242-245`.
2. Index-to-stable-reference JSON — `247-248`.
3. Initial candidate JSON and final-vs-evidence instruction — `250-253`.

**Arbiter system/user (`REVIEW_ARBITER_SYSTEM`, `prompts.py:256-286`)**

1. Neutral final-arbiter persona and advisory-only boundary — `257-258`.
2. Evidence-status and unresolved rule — `259-260`.
3. Evidence-tool insertion, sampling preference, per-turn cap, and max rounds — `262-264`.
4. Evidence-request schema — `265-269`.
5. Final conflict schema and status/proposed-value constraints — `271-278`.
6. User conflict-group payload and direct-final/selective-evidence instruction — `281-285`.

**Fixer system/user (`REVIEW_FIXER_SYSTEM`, `prompts.py:288-340`)**

1. Cautious-edit persona and temporary-candidate-only boundary — `289-291`.
2. All-confirmed-issues, minimum-change, single-complete-segment, and context-priority rules — `292-298`.
3. Language/punctuation insertions — `299-301`.
4. Exact echo fields and JSON-only provisional-patch receipt — `302-305`.
5. User payload order: style, book synopsis, chapter digest, relevant glossary, nearby pairs, confirmed issues, segment identity, source, target — `309-336`.
6. Final minimum-change and `complete`-last instruction — `338-339`.

#### L1 exclusions and zero per-call variance

Translator L1 already covers shared persona wording and generic method-triplet blocks; this report excludes those duplicated assertions. Reviewer-specific text that is zero per-call variance within a configured language pair:

- Basic-reviewer error taxonomy, conservative reporting threshold, complete-before-receipt rule, and literal output field names — `prompts.py:154-168`. Runtime renders only `src`, `tgt`, glossary, count, and pairs per call (`agents/reviewer.py:67-75`).
- Evidence-tool definitions and shadow-override interpretation — `prompts.py:182-196`.
- Evidence-agent candidate-verification rules, request/final protocol shapes, and candidate-coverage/evidence-reference restrictions — `prompts.py:199-202,210-238`; only `max_evidence_rounds` is configuration-derived at render (`agents/review_loop.py:493-498`).
- Arbiter advisory-only, unresolved, selective-evidence, and output-protocol rules — `prompts.py:257-278`; `max_evidence_rounds` likewise derives from config (`agents/review_loop.py:925-930`).
- Fixer temporary-only, all-issue/minimum-change/single-segment rules and exact output protocol — `prompts.py:289-305`. Its user headings are invariant, while all substituted content is per-segment (`agents/review_fixer.py:237-260`).

User-template headings are invariant, but no complete user payload block has zero per-call variance: glossary/pairs/candidates/conflicts/context/identity/source/target are supplied by callers (`agents/reviewer.py:68-75`, `agents/review_loop.py:504-520,932-936`, `agents/review_fixer.py:237-260`).

#### Output-schema example values and consumer evidence

The visible literal Chinese strings inside output JSON are schema-example values, not known persisted consumer values: basic-reviewer `type:"..."`, `detail:"简述"`, `suggestion:"修改后的译文或具体改法"` (`prompts.py:167`); evidence-agent candidate/verdict labels and placeholder texts (`219-233`); arbiter placeholder conflict/value/reason (`272-276`); fixer placeholder identity/hash/IDs/replacement (`303-304`).

Consumer evidence shows protocol keys—not these literal example values—are read:

- Basic reviewer consumes `issues`, requires last keys exactly `reviewed_segments`, `complete`, verifies count and `true`, then validates issue index/type/nonblank detail/suggestion (`agents/reviewer.py:110-129,138-165`).
- Shared agent/arbiter loop consumes `action`, `complete`, `requests`, request IDs/tools/arguments, and branches only on `final` or `request_evidence` (`agents/review_loop.py:290-345`).
- Evidence-agent final consumer requires exact candidate-ID coverage; consumes `verdict`, confirmed/dismissed detail/suggestion/reason, `consistency`, `evidence_refs`, and constrained `new_issues` (`agents/review_loop.py:530-632`).
- Arbiter final consumer consumes conflict ID, status, recommended value, reason, and evidence refs (`agents/review_loop.py:941-983`).
- Fixer requires exact field set, `complete` last/true, matching identity/hash/IDs, and nonblank changed replacement (`agents/review_fixer.py:294-347`).

No dummy *field* was evidenced in these reviewer schemas: each named output field is either directly consumed/validated or is required by shared protocol. Literal natural-language example values are not consumer-visible fields.

#### DO-NOT-TOUCH contracts

- **Basic-review receipt:** `reviewed_segments` then `complete` must be final two object keys (`prompts.py:166-179`); runtime requires this exact order, `reviewed_segments == len(sources)`, and `complete is True` (`agents/reviewer.py:112-122`).
- **Candidate verdict schema:** final evidence-agent `decisions` must cover every and only candidate ID (`prompts.py:217-238`; `agents/review_loop.py:533-547`). Dismissal needs nonblank reason; confirmation needs detail/suggestion directly or from original candidate (`agents/review_loop.py:555-595`). New issues are limited to current chunk and accepted issue types (`599-631`).
- **Arbiter verdict schema:** `conflict_id` must match; `supported_issue_ids` and `rejected_issue_ids` must be omitted from model output; `suggested` values must match an input proposal (`agents/review_loop.py:941-972`). Runtime derives support/rejection itself (`962-982`).
- **Fixer receipt:** exact five-field set, `complete` final and true; echo `segment_ref`, `before_hash`, and all input `issue_ids`; return a changed, nonblank complete replacement (`prompts.py:302-305`; `agents/review_fixer.py:294-347`).

## Caveats / Not Found

- Requested reviewer-stage sample set is absent from `llm_pairs_000`–`050`; therefore no 3–5 reviewer calls could be eye-scanned. This is an observed search result, not a claim about later capture files.
- Task runtime resolver previously returned no active task. Output path follows explicit task path supplied in prior context.
- No word-level editing recommendations made; report records block ownership and runtime-consumed contracts only.
