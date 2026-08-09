# Backend Development Guidelines

> Best practices for backend development in this project.

---

## Overview

This directory contains guidelines for backend development. Each file documents the project's **actual conventions** (not ideals), with `file:line` anchors and real code snippets from the codebase.

---

## Guidelines Index

| Guide | Description | Status |
|-------|-------------|--------|
| [Directory Structure](./directory-structure.md) | Module organization and file layout | Ready |
| [Database Guidelines](./database-guidelines.md) | sqlite3 stdlib + JSON state persistence | Ready |
| [Error Handling](./error-handling.md) | Exception hierarchy, protocol errors, CLI exit codes | Ready |
| [Logging Guidelines](./logging-guidelines.md) | Rich console + per-book JSONL event log | Ready |
| [Quality Guidelines](./quality-guidelines.md) | ruff, pytest, naming, required patterns | Ready |

---

## How These Guidelines Were Filled

For each guideline file:

1. **Actual conventions** — documented from real codebase evidence, not ideals
2. **Code examples** — with `file:line` anchors pointing to real source files
3. **Forbidden patterns** — listed in "Common Mistakes" sections, grounded in evidence

The goal is to help AI assistants and new team members understand how THIS project works.

---

**Language**: All documentation is written in **Chinese** (code identifiers, file names, and commands remain in English). This overrides the template default; the codebase uses Chinese docstrings, comments, and user-visible strings throughout.
