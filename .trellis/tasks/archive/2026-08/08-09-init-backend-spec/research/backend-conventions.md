# Backend Conventions — Evidence Recon (Wenyi / trans_novel)

> Recon by explorer ses_01a3d6ceeffeiM53F4Rv1okutU. Feeds .trellis/spec/backend/*.md fill-in.
> File:line anchors refer to repo root.

## Project Identity

- Wenyi — "One command, from EPUB to a readable Chinese translation" (README.md:5). Multi-agent long-form novel translation: prescan → glossary → translate → polish → review → QA.
- Python >= 3.10, uv-managed (uv.lock, .venv), Python 3.12 (.python-version). **Not Node** (no package.json/tsconfig).
- Single package `trans_novel/`, hatchling wheel (pyproject.toml:61-62). Entry `trans_novel = "trans_novel.cli:main"` (pyproject.toml:52); Typer + Rich CLI; `__main__.py` PyInstaller path.

## 1. Directory Structure

- Feature-first layered modules, flat inside each layer:
  - `ingest/` — format readers (epub_chapters, epub_reader, epub_toc, fb2_reader, html_reader, pdf_reader, pdf_to_html, text_reader), pydantic `models.py` (Document→Chapter→Segment), `segmenter.py`, `errors.py`
  - `llm/` — `base.py` (`LLMClient` ABC), `factory.py` (build_client), `providers/` (_openai_compatible, deepseek, gemini, fake), `retrying.py`, `json_parser.py`, `usage.py`, `tiers.py`
  - `agents/` — one class per agent (translator, polisher, analyzer, synopsis, reviewer, review_loop, review_fixer, consistency, annotation_aligner, langprofile) + `base.py` (`Agent`)
  - `glossary/` — extractor, resolver, store (sqlite)
  - `pipeline/` — `orchestrator.py` (~3072 lines, drives all), `runstore.py` (state persistence), `context.py`, `review_evidence.py`, `review_run.py`, `checks.py`
  - `assemble/` — `writer.py` (EPUB/HTML/PDF export), `translator.py` (batch alignment), `report.py`, `about.py`
  - `postprocess/punct.py` — deterministic punctuation normalization
- Config: root `config.yaml` ← pydantic `config.py`; CLI auto-creates default config (cli.py:78-93).
- Runtime dirs (gitignored): `state/<book-slug>/` JSON state; `output/` generated books. Layout doc: runstore.py:1-14.
- Docs: `docs/` (usage.md, configuration.md, pipeline.md + zh/); CONTRIBUTING.md.

## 2. Database

- **No ORM, no Postgres, no RLS/Supabase, no migration framework.**
- sqlite3 stdlib only: per-book `glossary.db` via `glossary/store.py` `GlossaryStore`. Tables `glossary` (source unique) + `term_conflicts`; schema created inline (no migration tooling).
- Main persistence = JSON files on disk: `RunStore` (pipeline/runstore.py) — atomic write via tmp + `os.replace` (runstore.py:132-138); cross-process lock fcntl/msvcrt via `store.lock()` (runstore.py:52-78); checkpoint/resume via manifest.json chapter status (`STATUS_PENDING/DONE`, runstore.py:28-29).
- Naming: snake_case everywhere (columns `source/target/reading/type/gender/aliases/status`; JSON keys `source_lang`, `state_dir`). Glossary types are **Chinese constants**: `TYPE_PERSON = "人物"` etc. (store.py:18-23).

## 3. Error Handling

- Small layered hierarchy:
  - `ingest/errors.py` — `IngestError(RuntimeError)` → `MinerUError` → `MinerUTimeoutError` (user-facing input errors)
  - `llm/json_parser.py:12` — `JsonParseError(ValueError)`; `assemble/translator.py:18` — `AlignmentError(Exception)`
- Protocol errors = `ValueError` subclasses with **stable snake_case string codes**: `ReviewOutputError("malformed_json")` (reviewer.py:99-164), `ReviewFixerProtocolError("invalid_issue_id")` (review_fixer.py), `AnnotationAlignmentError("marker_count_mismatch")` (annotation_aligner.py), `ReviewLoopProtocolError`
- CLI boundary catches → Chinese red message + exit code: `except (IngestError, ImportError, OSError, ValueError)` → `console.print(f"[red]错误：{error}[/]")` → `typer.Exit(1)` (cli.py:268-270, 398-400, 548-550). Validation-style → `Exit(2)` (cli.py:205, 337).
- Agent default-fallback: `Agent._ask_json/_ask_text` return `default` on any Exception; `_RAISE = object()` sentinel to re-raise (agents/base.py:15, 26-86). `# noqa: BLE001` with justification.
- LLM retry: tenacity selective (llm/retrying.py) — `retry_reason()` retries 408/409/429/5xx + `x-should-retry` override + timeout/connection; permanent-fail: InvalidURL, LocalProtocolError, UnsupportedProtocol, SSLCertVerificationError (retrying.py:112-121); `Retry-After` respected, exp jitter max 30s; exhaustion re-raises **original** error (retrying.py:272). `raise ... from error` chaining (json_parser.py:43).
- Config misuse → `ValueError` with Chinese message (factory.py:44, providers/gemini.py:38).

## 4. Logging

- stdlib `logging`; only 2 logger sites: `llm/base.py:16`, `llm/retrying.py:23` (`_LOGGER = logging.getLogger(__name__)`).
- **No logging configuration anywhere** (no basicConfig/dictConfig/setLevel/addHandler).
- Real observability two-channel:
  1. **Rich console** UX — `Console()` cli.py:107, `[red]/[green]/[yellow]/[bold]` markup
  2. **Per-book JSONL event log** `state/<book>/events.jsonl` via `RunStore.log_event(event, **data)` — append `{ts, event, ...}`, `sort_keys=True, ensure_ascii=False` (runstore.py:290-307). Thread-safe sink injection `client.set_event_sink(store.log_event)` (cli.py:767; llm/base.py:28-42); sink failures swallowed (`noqa: BLE001`) so observability never alters semantics.
- Event names: `llm_retry_wait`, `llm_retry_exhausted` (retrying.py:224, 249) + `_LOGGER.warning/error` key=value prose. `_error_fields()` strips request/response bodies + API keys (retrying.py:197-204).

## 5. Quality

- Ruff: pyproject.toml:38-46 — target-version py310, line-length 100, select E/W/F/I, ignore E501 (long Chinese prompt literals). Pre-commit: ruff-check `--fix` + ruff-format (.pre-commit-config.yaml).
- pytest: `testpaths = ["tests"]` (pyproject.toml:48-49); 20 test files, offline (tests/fake_llm.py routing_handler per agent type), tmp dirs + `unittest.mock.patch`.
- CI: `.github/workflows/tests.yml` — py3.10/3.12 matrix, `uv sync --locked --group dev`, `pytest -q`; `build.yml` PyInstaller.
- Naming: snake_case funcs, PascalCase pydantic, `_`-privates, SCREAMING_SNAKE constants (STATUS_*, KIND_*, TYPE_*), `from __future__ import annotations` atop every module, modern `X | None`, frozen dataclasses (JsonParseResult, RetryReporter), `__all__` exports.
- **Docstrings/comments/user-visible strings are Chinese** (project convention).
- Git: conventional commits with scope (`fix(llm): ...`, `feat:`, `docs:`); dev→main PRs; current branch feat-v0.4.1.

## Notable Tension

- `.trellis/spec/backend/index.md:38` says docs in **English** (template default), but the codebase is Chinese-commented. Decision needed: spec language.

## Fill-in Targets

`.trellis/spec/backend/` 5 placeholder files: directory-structure.md, database-guidelines.md, error-handling.md, logging-guidelines.md, quality-guidelines.md (each: Overview / sections / Common Mistakes skeleton). index.md statuses "To fill".