# Research: speech review UI contract and UX

- **Query**: Inspect `uv run ./trans_novel speech`, its state/data path, repository persistence helpers, vendor InkOS source, tests/dependencies/specs, and credible UX material for dense local dialogue/speaker review.
- **Scope**: mixed
- **Date**: 2026-09-18

## Findings

### Files Found

| File Path | Description |
|---|---|
| `trans_novel/cli.py:232-280` | Existing command input-file validation and source-file-to-`RunStore` resolution. |
| `trans_novel/cli.py:2536-2698` | Sole `speech` subcommand: `speech fix`; reads a chapter or one `ch/seg`, mutates segment metadata, and logs an event. |
| `trans_novel/agents/dialog_attribution.py:45-53,334-503` | Dialogue candidate detection and generated speaker metadata state machine. |
| `trans_novel/pipeline/understanding.py:573-630` | Chapter-character filtering, prefill invocation, chapter save, and `dialog_prefill` event. |
| `trans_novel/ingest/models.py:22-86` | Pydantic `Segment` and `Chapter` serialization contract. |
| `trans_novel/pipeline/runstore.py:1-16,67-118,190-204,404-422,531-542` | State layout, interprocess locks, atomic JSON, chapter persistence, and JSONL event append. |
| `tests/test_speech_fix_cli.py:25-325` | Exercised CLI behaviour and fixture state shape. |
| `tests/test_dialog_prefill.py:740-812` | Auto-prefill and confirmed-segment preservation assertions. |
| `state/..._All/chapters/ch10.json:61-127` | Real dialogue examples with `auto` speaker and `unresolved` null speaker. |
| `state/..._All/analysis.json:11-160` | Real `analysis.json.characters` entries, including source, target, aliases, and pragmatics. |
| `vendor/github.ai.novel.inkos/packages/studio/src/pages/TranslationManager.tsx:22-44,412-460` | Vendor translation data view and two-column source/target preview. |
| `vendor/github.ai.novel.inkos/packages/studio/package.json:1-74` | Vendor Studio package/toolchain/dependencies. |
| `.trellis/spec/backend/{index,directory-structure,database-guidelines,logging-guidelines}.md` | Backend contracts relevant to state, persistence, and events. |

### Command and State Contracts

#### CLI surface

- `speech` is a Typer subgroup labelled dialogue-attribution manual review (`trans_novel/cli.py:128-132`). Registered speech action is only `speech fix` (`cli.py:2536`).
- Invocation accepts source **file** argument plus either `--chapter N` or `--idx <ch>/<seg>` (`cli.py:2537-2547,2617-2625`). `_runstore_for()` validates the source file and derives `state/<slug>` from source document title; it does not create state (`cli.py:232-236,271-280`).
- `--idx` mode requires a non-empty `--speaker`, validates chapter and segment bounds, enters `store.lock()`, writes `meta.speaker`, `meta.conf=1.0`, `meta.status="confirmed"`, saves chapter, then logs `speech_fix` with `provenance="human"` (`cli.py:2566-2614`).
- `--chapter` mode identifies review items solely by presence of `meta.speaker` or `meta.status`, displays `seg` id/source prefix/speaker/conf/status, and supports selection parsing (`cli.py:2627-2668`). Selected items become `confirmed`; an entered replacement speaker also gets `conf=1.0` (`cli.py:2670-2698`).
- Existing command has no separate clearing operation and no CLI-side character-roster membership validation. This is direct code observation: `speaker.strip()` is required for `--idx` (`cli.py:2583-2586`) and assignments at `cli.py:2601`/`2687` do not compare against `analysis.json`.

#### Segment/character shape

- `Segment` persisted fields are `index`, `source`, `kind`, `target`, `anchor`, `resource_href`, `cont`, `source_annotated`, `polished`, and `meta`; serialization is `model_dump()` and recovery is Pydantic `model_validate()` (`trans_novel/ingest/models.py:22-61`). `Chapter` serializes `index`, `title`, `segments`, `href`, `template`, and `meta` (`models.py:64-86`).
- The actual state example shows dialogue segment `index=4` with source/target/EPUB anchor/resource and `meta={speaker:"ＯＬさん", conf:0.95, status:"auto", nlp_digest:...}`; next dialogue has `speaker:null`, `conf:0.9`, `status:"unresolved"` (`state/.../chapters/ch10.json:61-127`).
- Attribution only considers Japanese `text` segments containing Japanese/Chinese quote characters or a leading multi-dash (`dialog_attribution.py:45-53,358-370`). Candidate result shape is `speaker` (string or null), numeric `conf`, and status `auto` or `unresolved`; high confidence requires a non-null roster-whitelisted speaker (`dialog_attribution.py:471-503`).
- Attribution skips `confirmed` and `mixed` segments. Non-dialog results delete `speaker`, `conf`, and `status`; narrative segments receive none of those keys (`dialog_attribution.py:340-355,458-500`).
- Character whitelist is derived from `analysis.json.characters[].source` plus `aliases` (`dialog_attribution.py:56-66`). Actual character rows contain `source`, `target`, `reading`, `gender`, `pragmatics`, `aliases`, and further evidence fields (`state/.../analysis.json:11-160`). Pipeline filtering supplies a chapter-specific character subset before attribution (`pipeline/understanding.py:573-617`).
- Pipeline re-enters attribution while any text segment has `status` `auto` or `unresolved`; confirmed/mixed segments are treated as manual locks (`pipeline/understanding.py:596-607`). Tests assert a confirmed speaker remains unchanged after prefill (`tests/test_dialog_prefill.py:757-785`).

#### Read/write primitives and on-disk layout

- `RunStore` owns `state/<book>/`: `manifest.json`, `chapters/ch{n}.json`, `analysis.json`, `events.jsonl`, `glossary.db`, review and other runtime artifacts (`pipeline/runstore.py:1-16,120-188`; backend directory spec `directory-structure.md:204-239`). Real state directory contains `.run.lock`, `.state.lock`, `.events.lock`, manifest/analysis/chapters, JSONL logs, glossary DB, and NLP assets.
- Chapter APIs are `load_chapter(ci)` and `save_chapter(chapter)`; save obtains `state_lock()` and writes the whole `Chapter.to_dict()` JSON atomically (`pipeline/runstore.py:404-422`). `_write_json()` writes `<path>.tmp` then uses `os.replace()` (`runstore.py:190-204`).
- Full-book mutation serialization is `RunStore.lock()` / `.run.lock`; brief state writes use `.state.lock`; event appends use `.events.lock` (`runstore.py:67-118`). Speech mutation uses the full-book lock (`cli.py:2587-2604,2682-2689`).
- `log_event()` appends `{ts,event,...data}` JSONL under an event lock (`runstore.py:531-542`). Speech writes an event carrying chapter, segment, speaker, and `provenance="human"` (`cli.py:2605-2611,2690-2697`). CLI test verifies this event is present (`tests/test_speech_fix_cli.py:175-195`).
- Backend spec states JSON state is primary runtime persistence and `glossary.db` is separate sqlite terminology storage (`database-guidelines.md:9-16,112-143`). Logging spec records Rich console plus per-book JSONL as the project observability channels (`logging-guidelines.md:11-15,40-58`).

### Vendor and Dependency Inventory

- Root project is Python 3.10+ and declares no web server/frontend runtime package. Runtime dependencies include Typer/Rich/Pydantic; dev dependencies include pytest and ruff (`pyproject.toml:1-28,38-60`).
- Vendor InkOS Studio is a separate AGPL-3.0 TypeScript package (`vendor/.../packages/studio/package.json:1-17`) with Vite, React 19, Hono, TypeScript, Tailwind, Zustand, Vitest, and Playwright (`package.json:22-31,33-73`).
- Vendor's translation detail contract is independently shaped as source/target/optional notes (`TranslationManager.tsx:22-44`). Its UI renders selectable chapter cards plus a scrollable, two-column source/target segment preview (`TranslationManager.tsx:412-460`).
- Studio source search found only story-playback/tree speaker rendering (`StoryPlayer.tsx:94-99`, `StoryGraphTree.tsx:190-195`), not a speaker-label review API or a reader for this repository's `state/<book>` shape. Its translation server endpoints operate below vendor `translations/` (`vendor/.../src/api/server.ts:6313-6450`), distinct from repository `state/`.

### External References: Dense Review Interaction and Accessibility

- [WAI-ARIA Authoring Practices: Grid Pattern](https://www.w3.org/WAI/ARIA/apg/patterns/grid/) — Defines an interactive data grid as a composite widget with one Tab stop and directional navigation; documents arrows, Page Up/Down, Home/End, and enter/F2/escape mode changes for editable cells. It also cautions that grid authors must manage focus movement. This is relevant when a review display is treated as an interactive, multi-column record list.
- [WAI-ARIA Authoring Practices: Combobox Pattern](https://www.w3.org/WAI/ARIA/apg/patterns/combobox/) — Defines select-only and editable choices from a collection; documents associated popup roles, `aria-expanded`, `aria-controls`, `aria-activedescendant`, and keyboard semantics. Relevant to constrained character-name selection.
- [WCAG 2.2: Focus Appearance (2.4.13)](https://www.w3.org/WAI/WCAG22/Understanding/focus-appearance.html) — Requires a keyboard-focus indicator at least equivalent in area to a 2 CSS-pixel perimeter and at least 3:1 change-of-contrast. It explicitly includes focusable grid cells as a subcomponent example.
- [WCAG 2.2: Contrast (Minimum) (1.4.3)](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) — Requires 4.5:1 text/background contrast for normal text and 3:1 for large text; applies to text shown on hover and keyboard focus.
- [Nielsen Norman Group: Keyboard Accessibility](https://www.nngroup.com/articles/keyboard-accessibility/) — Describes sequential keyboard access, visible focus, keyboard access for all interactive elements, and a skip-navigation mechanism for long control lists. This is general interaction guidance rather than a project-specific contract.

### Related Specs

- `.trellis/spec/backend/index.md:37-113` — Pre-development persistence, lock, data-flow, and quality checklist.
- `.trellis/spec/backend/directory-structure.md:204-239` — Runtime state directory and sidecar layout.
- `.trellis/spec/backend/database-guidelines.md:112-143` — Atomic JSON and locking conventions.
- `.trellis/spec/backend/logging-guidelines.md:40-58` — Event JSONL record format.

## Caveats / Not Found

- No HTTP/JSON service interface for `RunStore` or `speech fix` was found in `trans_novel/`; current public interaction is Typer/Rich CLI.
- No root frontend dependency or local web-server dependency is declared in `pyproject.toml`.
- No pre-existing repository web UI or test suite for dialogue/speaker review was found; related tests cover CLI and attribution agent behaviour only.
- State is gitignored and book-specific. Evidence above uses present local state directory; shape is defined by Pydantic/RunStore code, while available chapters/characters vary by book.
- Vendor InkOS is present as source data under `vendor/`, but its translation runtime/data directory and interfaces are separate from this project's `state/<book>` contract.
