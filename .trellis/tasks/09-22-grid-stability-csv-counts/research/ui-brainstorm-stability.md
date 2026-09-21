# Grid stability + CSV grep counts — UI brainstorm

## Evidence

- [KNOWN, HIGH] Current workbench derives `visibleRows` again whenever `grepCounts` changes, then sorts it by `grep_count`; pending rows use `-1`. `TermReviewWorkbench.tsx:62-72`.
- [KNOWN, HIGH] `useGrepCounts` begins up to six `fetchOccurrences()` calls, puts each arrival into state, and therefore re-renders the workbench once per arrival. `useGrepCounts.ts:5-49`.
- [KNOWN, HIGH] CSV export declares `grep_count` as field 14 and calculates it once during export; exported rows are sorted descending by that value. `trans_novel/glossary/export.py:384-424`.
- [KNOWN, HIGH] Real current CSV header has `grep_count` as column 14; first data row has value `580`. `state/..._All/glossary_candidates.csv:1-2`.
- [KNOWN, HIGH] Existing filter state has only server-side `status`/`search` and client-side `verdict`; no confirmation (`keep`) dimension exists. `useGlossaryReview.ts:11-50`.
- [KNOWN, HIGH] Current dirty shape cannot change `keep`; current grid reads it only. `GlossaryDirtyOp` plus `EditableTermGrid` current contract.
- [KNOWN, LOW] Prompt names a `波多江 = 2239` proof. I did not independently confirm that number from current `glossary_candidates.csv`: direct opened rows show other values, while exact-source search returned historical `glossary_candidates.v0.csv` / `nlp_fix_pack.csv` evidence with `292`. This must be rechecked by implementation validation; it must not steer design.

## First principle: reviewer owns row position

**Invariant:** while a reviewer stays in one view, every still-visible source keeps its visual index. Network completion, count availability, selection, dirty creation, and refresh may update cell content but must not move that source. A row can move only after an explicit user sort or filter action; it can disappear only because it no longer matches that filter.

This is stronger than “keep selectedSource.” Keeping selection while surrounding rows move still breaks repeated scanning, makes clicks hit changing targets, and creates needless layout work.

## Semantic split

| Concern | Authority | UI rule | Best practice |
|---|---|---|---|
| Live glossary row | glossary API / `useGlossaryReview` | target, status, keep, dirty merge | Preserve existing hook as mutation and revision authority. |
| Frequency count | `glossary_candidates.csv` exported snapshot | source → non-negative count, or unavailable | Read once in backend with list load; never derive via per-source occurrence reads. |
| Confirmation slice | live `status` + live `keep` | unconfirmed = `status === ok && keep === false` | Make confirmation an explicit independent dimension, not an overloaded verdict. |
| Visual order | workbench view state | stable source sequence | Materialize order at user intent boundary, never as a side effect of data arrival. |
| Selection | workbench view state | source identity only | Pin by source; do not pin by transient index. |

`verdict` remains evidence classification (`keep` / `noise`), not confirmation. “confirmed” means glossary `keep=1`; “unconfirmed” means `keep=0` within whatever status slice the reviewer selects.

## Geju — clean target

1. One glossary list request returns live terms and one CSV-derived `source → grep_count` batch. No frontend `fetchOccurrences` fan-out. `useGrepCounts` disappears.
2. Backend reads CSV once per list request, matches count by source, and returns an explicit count availability state. CSV omission is normal UI state, not a client retry problem.
3. Default view is `status=ok` plus confirmation=`unconfirmed`; therefore retired and confirmed rows do not mingle with review work.
4. Workbench constructs a `frozenSourceOrder` only at an explicit filter/sort action. It renders current rows in that sequence. Incoming count data cannot re-rank it.
5. CSV unavailable: count column stays visible but gray, cells show `—`, tooltip exactly `trans-novel glossary export <input>`. Preserve current source order rather than pretending unknown counts are `-1` and sorting them.

### UML-ready contract sketch

```text
GlossaryFilters
  status: "ok" | "conflict" | "retired" | null
  verdict: "keep" | "noise" | null
  confirmation: "unconfirmed" | "confirmed" | "all"
  search: string

Glossary list payload
  terms: GlossaryTermRow[]                 // live DB truth
  grepCounts: Map<source, integer> | null  // CSV snapshot; null = CSV unavailable
  grepCountsStatus: "available" | "unavailable"
  glossaryRevision: string

TermReviewWorkbench
  props: terms, grepCounts, grepCountsStatus, filters, dirty, revision
  state: selectedSource, sort, frozenSourceOrder, viewEpoch, actionTab
  events:
    userChangeFilter(next) -> create viewEpoch -> list load -> freeze matching order once
    userChangeSort(next) -> create viewEpoch -> freeze sorted order once
    listRefresh(rows/counts) -> update cell data; preserve retained source order;
                               append newly matching sources after retained sequence
    selectSource(source) -> change selection only

TermToolPanel
  props: filters, sort, grepCountsStatus
  events: setStatus, setVerdict, setConfirmation, setSearch, setSort
  contract: default controls express status=ok + confirmation=unconfirmed

EditableTermGrid
  props: frozen rows, selectedSource, grepCountsStatus
  contract: count cell is data-only; no count arrival may change row order
```

`Map` is contract notation, not a JSON instruction. Wire response as JSON-safe record or row field during implementation.

## Goudi — minimum proof

### Recommended first slice

1. Remove client `useGrepCounts` and every count-triggered list state update.
2. Add one backend-provided batch count map to the already-loaded glossary data path; use CSV values only.
3. Add `confirmation` filter; initialize to `unconfirmed` and status to `ok`.
4. Freeze the sequence on each deliberate sort/filter event. For refresh, retain old relative order for still-matching sources; append newly eligible sources at end in current selected-sort order.
5. Render unavailable CSV as gray `—` plus required tooltip.

### Proof gates

- Load a list containing `波多江` only after independently locating its actual CSV count; verify its rendered value equals CSV, not a grep response.
- Select first unconfirmed row ten times while counts/list state settle: source order remains byte-for-byte unchanged.
- Switch unconfirmed → confirmed → unconfirmed: each switch is one intentional reorder; no subsequent network response reorders it.
- Network log shows one glossary list/count batch and zero count-related occurrence GETs.
- Missing CSV renders gray count cells and exact export instruction.

### Explicit cuts

- No virtualizer, backend sorting parameter, per-row count retry, live occurrence target, or CSV format change.
- No attempt to make count values live; CSV is an export snapshot.
- No automatic sort refresh when a newer CSV arrives.

### Stop rule

Stop this task after count payload, stable order, default confirmation slice, unavailable state, and proof gates work. If scrolling remains slow after no count-driven reorders and no fan-out requests, measure separately before proposing virtualization.

## Filter and layout interaction

Default toolbar state should read plainly as **状态：ok** and **确认：待审**. Keep status, verdict, confirmation, and search as visible separate controls:

| Control | Meaning | Default |
|---|---|---|
| 状态 | server status slice | `ok` |
| 确认 | live keep state within status slice | `待审` (`keep=0`) |
| 判定 | evidence verdict | all |
| 搜索 | source/target query | empty |
| 排序 | frozen ordering criterion | grep count descending |

The count column belongs beside review evidence, with right-aligned tabular numerals. Unavailable should be muted but not removed: removing the column shifts table geometry and makes the absence harder to diagnose. Tooltip belongs to both the muted header and `—` cells so keyboard/mouse users can discover recovery path.

## Adversarial review

| Situation | What can break | Severity | Cheapest guard |
|---|---|---:|---|
| Dirty edit changes `keep` | [KNOWN] Current dirty model has no `keep`, so grid editing cannot cause this now. Future keep editing could make a row cease matching `unconfirmed`. | Medium | Filter against effective row only if a future keep patch is introduced; then remove that source, keep selection on next frozen neighbor. |
| Adopt / save refresh changes keep | [KNOWN] Adopt reloads list and clears same-term dirty; default unconfirmed view can legitimately lose adopted row. | Medium | Preserve relative order of retained sources; if selected row disappears, focus next source in frozen order rather than re-sort all rows. |
| Refresh adds terms | [GUESS] A live list may gain sources not in current frozen order. | Low | Append newly matching sources after retained rows; only next explicit sort/filter may place them by count. |
| CSV stale versus live glossary | [GUESS] CSV can lack a just-created source or report an older frequency. | Medium | Return availability separately from per-source absence; render missing entry `—`, do not infer zero or trigger grep. Label it export snapshot if product needs freshness disclosure. |
| CSV missing | [KNOWN] PRD requires a recovery instruction. | High | `grepCountsStatus=unavailable`, muted fixed-width column, exact tooltip; no fallback fan-out. |
| Filter request resolves out of order | [GUESS] Existing list hook lacks a request-sequence guard. | Medium | Bind payload application to current filter/view epoch; discard older filter response. |
| User changes sort while list request is pending | [GUESS] Response could otherwise freeze using previous sort. | Medium | Build frozen order only with current explicit sort/filter epoch after its matching payload arrives. |
| Count map has duplicate/missing source keys | [GUESS] CSV `term` and glossary `source` may drift. | Medium | Backend emits a source-keyed map; frontend treats absent key as unknown, not zero; log/test mismatch count. |

## Options and recommendation

| Option | Stability | Request cost | Trade-off | Verdict |
|---|---:|---:|---|---|
| Keep progressive fan-out, debounce sort | Weak: delayed jumps remain | N occurrence GETs | Masks symptom, retains expensive side effect | Reject |
| Keep fan-out, freeze order | Good | N occurrence GETs | Stops jumping but violates CSV SSOT and still loads browser/network | Reject |
| CSV batch, re-sort every refresh | Partial | 1 batch | No fan-out, but refresh can still move rows under reviewer | Reject |
| **CSV batch + frozen view sequence** | **Strong** | **1 batch** | Counts are export-snapshot freshness, not live occurrence truth | **Recommend** |

## Decision

Adopt **CSV batch + frozen view sequence**, with default `status=ok` and confirmation=`unconfirmed`. It removes root cause rather than throttling it: count arrival ceases to be a row-order event, and all remaining reorder paths are explicit user intent or genuine filter exclusion.
