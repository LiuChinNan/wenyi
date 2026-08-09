# Init backend AI guidelines

## Goal

Fill `.trellis/spec/backend/` 5 placeholder templates with the project's **actual, codebase-grounded conventions**, so AI agents (trellis-before-dev / trellis-implement / trellis-check) follow Wenyi's real patterns instead of generic advice.

## Confirmed Facts (evidence: research/backend-conventions.md)

| Dimension | Fact |
|---|---|
| Stack | Python 3.12, uv, hatchling, single package `trans_novel/`, Typer + Rich CLI. **Not Node.** |
| Structure | Feature-first layers: ingest / llm / agents / glossary / pipeline / assemble / postprocess |
| DB | No ORM/Postgres. sqlite3 stdlib glossary (`glossary/store.py`) + JSON state (`pipeline/runstore.py`, atomic tmp+os.replace, fcntl lock) |
| Errors | Layered exceptions; protocol errors = ValueError subclass w/ stable snake_case code; CLI boundary → Chinese red msg + `typer.Exit(1)`; agent default-fallback w/ `_RAISE` sentinel |
| Logging | stdlib logging dormant (2 sites); real channels = Rich console UX + per-book `state/<book>/events.jsonl` event log (`log_event`) |
| Quality | ruff E/W/F/I, line-length 100, ignore E501; pytest offline; CI py3.10/3.12 via `uv sync --locked`; pre-commit ruff |
| Conventions | snake_case funcs, PascalCase pydantic, SCREAMING_SNAKE constants, `from __future__ import annotations`, **Chinese docstrings/comments**, conventional commits w/ scope |
| Tension | `index.md:38` template says "docs in English"; codebase is Chinese-commented → **已决策: 中文** (user, 2026-08-09) |

## Requirements

- R1: Fill all 5 backend spec files (`directory-structure.md`, `database-guidelines.md`, `error-handling.md`, `logging-guidelines.md`, `quality-guidelines.md`) with accurate conventions — no placeholder text remains.
- R2: Adapt template sections that don't fit (e.g. `error-handling.md` "API Error Responses" → CLI boundary/exit codes, since this is a CLI app, not an API).
- R3: Every major rule carries a `file:line` anchor and short real code snippet from the codebase.
- R4: Each file ends with Common Mistakes / forbidden patterns (real, evidence-based).
- R5: Update `index.md` status column `To fill` → `Ready` and fix the language note per decision.
- R6: Spec docs written in **中文**（用户决策 2026-08-09）；`index.md` 语言说明同步更新。

## Acceptance Criteria

- [ ] AC1: `grep "(To be filled by the team)" .trellis/spec/backend/*.md` → 0 hits.
- [ ] AC2: Each of the 5 files has Overview + ≥3 real sections + Common Mistakes with concrete content (no empty bullets).
- [ ] AC3: Spot-check ≥5 `file:line` anchors resolve to real files.
- [ ] AC4: `index.md` status column all "Ready"; language note reflects decision.
- [ ] AC5: Content matches recon evidence — no invented conventions (reviewer compares against `research/backend-conventions.md`).
- [ ] AC6: git diff limited to `.trellis/spec/backend/**` + task dir; no code changes, `pytest` untouched.

## Out of Scope

- No frontend spec layer (project has none).
- No new `guides/` additions, no tooling/config changes, no bilingual docs.
- No restructuring of spec file layout (5 files stay 5 files).

## Decisions

- D1: Spec 语言 = **中文**（用户选择，2026-08-09）。index.md:38 模板默认的"English"被覆盖。