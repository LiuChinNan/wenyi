# Research: dialogue review UX and batch state

- **Query**: Research authoritative UX/accessibility and open-source patterns for manually reviewing dialogue and assigning chapter-constrained speakers; connect findings to local state. User-selected save model: explicit batch save, no automatic persistence.
- **Scope**: mixed
- **Date**: 2026-09-18

## Findings

### Repository Facts

| Fact | Evidence |
|---|---|
| Reviewable dialogue is identified by a `Segment.meta` containing `speaker` or `status`. | `trans_novel/cli.py:2627-2632` |
| Existing CLI display includes segment index, first 30 source characters, speaker, confidence, and status. | `trans_novel/cli.py:2638-2647` |
| Persisted segment fields include `source`, `target`, `index`, `anchor`, `resource_href`, and open `meta`. | `trans_novel/ingest/models.py:22-61`; real example `state/.../chapters/ch10.json:61-127` |
| Actual dialogue state contains `auto` with a named speaker and `unresolved` with `speaker: null`; both include numeric `conf`. | `state/.../chapters/ch10.json:61-127` |
| Existing attribution distinguishes `auto`/`unresolved`, skips `confirmed`/`mixed`, and clears dialogue keys for model-classified non-dialogue. | `trans_novel/agents/dialog_attribution.py:340-355,458-503` |
| Chapter candidate characters are selected before attribution; attribution whitelist is character `source` + `aliases`. | `trans_novel/pipeline/understanding.py:573-617`; `trans_novel/agents/dialog_attribution.py:56-66` |
| Character records locally include `source`, `target`, `reading`, `gender`, `aliases`, and `pragmatics` with voice/deixis/register fields. | `state/.../analysis.json:11-160` |
| `speech fix` persists immediately under `store.lock()`; writes `speaker`, `conf=1.0`, `status="confirmed"`, saves whole chapter atomically, then appends `speech_fix`. | `trans_novel/cli.py:2587-2614,2679-2698`; `trans_novel/pipeline/runstore.py:190-204,404-422,531-542` |
| Existing CLI has no clear-speaker action: `--idx` requires non-empty `--speaker`; chapter selection without a replacement only confirms current metadata. | `trans_novel/cli.py:2583-2586,2670-2689` |
| Existing CLI does not compare a manually supplied speaker against the character whitelist before assignment. | Direct assignment at `trans_novel/cli.py:2601-2604,2685-2689`; whitelist exists only in attribution agent. |
| Vendor has a two-column, scrollable source/target translation preview; it has no repository-state speaker-review API. | `vendor/github.ai.novel.inkos/packages/studio/src/pages/TranslationManager.tsx:412-460`; speaker search results only in `StoryPlayer.tsx:94-99` and `StoryGraphTree.tsx:190-195`. |

### 1. Review-list Display, Scanning, and State Distinction

#### Authoritative/existing pattern evidence

- W3C distinguishes a static tabular presentation (`table`) from an interactive tabular widget (`grid`). A static table cells are not selectable/focusable; an interactive grid has one page Tab stop and directional movement, and can be used for editing/selection. [WAI-ARIA Table Pattern](https://www.w3.org/WAI/ARIA/apg/patterns/table/) and [Grid Pattern](https://www.w3.org/WAI/ARIA/apg/patterns/grid/).
- Grid keyboard model: arrows move cell focus; Page Up/Down, Home/End support larger data sets; editable cells need an explicit mode transition such as Enter/F2 and Escape to restore grid navigation. [WAI-ARIA Grid Pattern](https://www.w3.org/WAI/ARIA/apg/patterns/grid/).
- Adobe React Aria's open-source Table documentation demonstrates a scroll container, sticky header, named row-header column, row selection, controlled `selectedKeys`, `onSelectionChange`, `onRowAction`, and `keyboardNavigationBehavior="tab"` when cells contain interactive controls. Its example CSS represents focus and selected state separately with `data-focus-visible` and `data-selected` attributes. [React Aria Table](https://react-aria.adobe.com/Table); public implementation examples: [Table stories](https://github.com/adobe/react-spectrum/blob/main/packages/react-aria-components/stories/Table.stories.tsx) (multiple selection at lines 568-576) and [source/table example](https://github.com/adobe/react-spectrum/tree/main/packages/react-aria-components).
- WCAG 2.2 defines visible focus requirements: focus-indicator area at least equivalent to a 2 CSS-pixel perimeter and focus-state change contrast at least 3:1. [WCAG 2.2 Focus Appearance](https://www.w3.org/WAI/WCAG22/Understanding/focus-appearance.html). WCAG normal text minimum contrast is 4.5:1. [WCAG 2.2 Contrast Minimum](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html).

#### UX inference tied to available state

- **[INFERRED, HIGH]** A review record can be fully composed from already persisted data: row identity=`Segment.index`; source=`source`; translation=`target`; attribution=`meta.speaker`; confidence=`meta.conf`; workflow state=`meta.status`. These exact values appear in the CLI’s current list and the persisted chapter JSON. No additional state field is necessary for this display.
- **[INFERRED, HIGH]** Neighbouring context can be derived from ordered `Chapter.segments` and shown from adjacent existing `source`/`target` values. Segment order is persisted in `Chapter.segments`; `index` is the chapter-local identity (`ingest/models.py:22-86`). No context-specific persistence field exists.
- **[INFERRED, HIGH]** `auto`, `unresolved`, `confirmed`, and a client-side edited-but-unsaved value are distinct concepts. First three are repository values; edited-but-unsaved is necessary only in volatile UI state under the selected explicit-batch-save model and is not a supported `Segment.meta` persistence value. W3C guidance separately describes focus and selection states; React Aria similarly separates focus-visible and selected rendering.
- **[INFERRED, MED]** Where rows contain both review selection and speaker editing controls, W3C’s grid guidance documents the navigation conflict and React Aria documents `keyboardNavigationBehavior="tab"` for interactive cells. This is source-backed interaction behavior, not a repository contract.

### 2. Constrained Speaker Selection and Disambiguation

#### Authoritative/open-source pattern evidence

- W3C combobox pattern covers a chosen value from an allowed collection, including editable filtering restricted to discrete allowed values. It specifies labelled controls, popup state (`aria-expanded`), popup relationship (`aria-controls`), selected option state, and keyboard interactions for arrows, Enter, Escape, and standard text editing. [WAI-ARIA Combobox Pattern](https://www.w3.org/WAI/ARIA/apg/patterns/combobox/).
- W3C listbox guidance recommends type-ahead for lists with more than seven items and warns that long option names or repeated prefixes make screen-reader scanning slower. It also states that focus and selection are distinct except when a deliberate selection-follows-focus model is used. [WAI-ARIA Listbox Pattern](https://www.w3.org/WAI/ARIA/apg/patterns/listbox/).
- React Aria open-source examples show a `ComboBox` with a labelled input and an item list. [ComboBox stories](https://github.com/adobe/react-spectrum/blob/main/packages/react-aria-components/stories/ComboBox.stories.tsx) and [TokenField ComboBox list example](https://github.com/adobe/react-spectrum/blob/main/packages/react-aria-components/stories/TokenField.stories.tsx#L429-L449).

#### UX inference tied to available state

- **[INFERRED, HIGH]** Candidate values can be limited to currently selected chapter-character records because repository attribution already performs chapter filtering (`select_chapter_characters`) and validates model output against `source`/`aliases` whitelist. This limits choice without adding new stored data.
- **[INFERRED, HIGH]** Existing fields can supply searchable/displayable disambiguators without state migration: `source` is existing attribution identity; `aliases` supplies alternate match names; `target`, `reading`, `gender`, and selected `pragmatics` subfields offer identification/context. Actual data includes all those fields (`state/.../analysis.json:11-160`).
- **[INFERRED, MED]** A short option’s accessible label must contain enough existing identity information to distinguish candidates, while large detailed pragmatics text fits an associated description/detail surface rather than a single long listbox option. Basis: W3C listbox warning that each option is announced as a flat string and lengthy names degrade understanding.
- **[KNOWN, HIGH]** Repository persistence supports no dedicated human attribution provenance field in segment metadata. Existing human action is represented by `status="confirmed"`, `conf=1.0`, and an append-only `speech_fix` event containing `provenance="human"` (`cli.py:2601-2611`).

### 3. Explicit Batch Save, Dirty State, Errors, Filters, and Keyboard Access

#### Authoritative/existing pattern evidence

- MDN describes `beforeunload` as browser confirmation intended to prevent unsaved-data loss. Modern browsers use generic text, require prior user interaction, and may not fire reliably on mobile; MDN says attach it only while unsaved changes exist and remove it otherwise. [MDN: `beforeunload`](https://developer.mozilla.org/en-US/docs/Web/API/Window/beforeunload_event).
- W3C modal-dialog guidance requires focus to move into an opened dialog, Tab/Shift+Tab to remain within it, Escape to close it, and focus to return to invoking control on close. For a destructive/irreversible action it notes initial focus may be placed on least-destructive action. [WAI-ARIA Modal Dialog Pattern](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/). The alert-dialog pattern defines `alertdialog`, modal state, label, and description for confirmation/error messages. [WAI-ARIA Alert Dialog Pattern](https://www.w3.org/WAI/ARIA/apg/patterns/alertdialog/).
- GOV.UK Design System validation guidance states errors should preserve entered information, expose a top summary, move keyboard focus to that summary, and place field-level messages beside invalid fields. It distinguishes client-side from server-side validation and says server-side validation remains required. [GOV.UK Validation](https://design-system.service.gov.uk/patterns/validation/).
- W3C Grid documents selection keyboard affordances and scrolling keys for large lists. W3C Listbox documents type-ahead and Home/End. [Grid Pattern](https://www.w3.org/WAI/ARIA/apg/patterns/grid/); [Listbox Pattern](https://www.w3.org/WAI/ARIA/apg/patterns/listbox/).

#### UX inference tied to available state

- **[KNOWN, HIGH]** Explicit batch save is user-selected requirement, not current CLI behavior. Current CLI persists each selected edit immediately under `.run.lock` (`cli.py:2587-2614,2679-2698`).
- **[INFERRED, HIGH]** Under explicit batch save, dirty state can be calculated by comparing volatile intended speaker values against loaded `Segment.meta.speaker`/`status`, rather than storing a draft file. This avoids unsupported persistent draft data; repository field/state facts cited above support comparison, not a prescribed UI implementation.
- **[INFERRED, HIGH]** Any navigation/change-of-book/change-of-chapter confirmation is applicable only when that derived dirty set is non-empty. MDN supports attaching browser unload warning only during unsaved changes; W3C defines keyboard and focus behavior for an in-page confirmation dialog.
- **[INFERRED, HIGH]** Server/save validation can be summarized by segment identity and message because `Segment.index` is stable within chapter JSON and existing CLI validates chapter existence and segment bounds (`cli.py:2589-2599`). GOV.UK guidance supplies the error summary + field-level error accessibility pattern.
- **[INFERRED, HIGH]** Candidate filters can be calculated from already loaded `meta.status`, null/non-null `meta.speaker`, numeric `meta.conf`, and client dirty comparison. The current repository does not define UI filter names, saved filter state, or a filter contract.
- **[KNOWN, HIGH]** A save path needs whole-book serialization and atomic chapter output to match current repository behavior: `RunStore.lock()` (`pipeline/runstore.py:97-100`) plus `save_chapter()` state lock and temp-file replacement (`runstore.py:190-204,404-408`).

### Related Specs

- `.trellis/spec/backend/index.md:37-113` — state-contract, lock, and quality checklist.
- `.trellis/spec/backend/directory-structure.md:204-239` — `state/<book>` runtime layout.
- `.trellis/spec/backend/database-guidelines.md:112-143` — atomic JSON and cross-process locking.
- `.trellis/spec/backend/logging-guidelines.md:40-58` — JSONL event format.

## Caveats / Not Found

- No existing repository API defines batch submission, volatile dirty-state representation, save-error response shape, filters, or web navigation confirmation.
- `status="mixed"` is an attribution-agent skip condition, but current `speech fix` does not present a separate operation to create it (`dialog_attribution.py:342`; `cli.py:2536-2698`).
- Clearing a speaker is stated in task requirements but has no matching existing CLI operation; current data permits `speaker: null` for unresolved auto-attribution (`state/.../chapters/ch10.json:79-93`), while manual `--idx` requires a nonempty speaker.
- The React Aria references are open-source patterns, not present root-project dependencies (`pyproject.toml:7-28`). Their APIs are illustrative external evidence only.
