# Research: local web launch, packaging, and API boundary

- **Query**: Research launch shape for `uv run trans-novel speech web <source-file>`: localhost-only Python service, browser open, `./frontend` TypeScript UI, static build, API boundary, shutdown, and testing.
- **Scope**: mixed
- **Date**: 2026-09-18

## Findings

### Existing Project Interfaces and Tooling

| File Path | Evidence |
|---|---|
| `pyproject.toml:1-28,38-70` | Root project is Python >=3.10; runtime has Typer/Rich/Pydantic but no HTTP server/web framework; hatchling is build backend and `trans-novel` maps to `trans_novel.cli:main`. |
| `trans_novel/cli.py:107-143,2536-2698,3868-3878` | Typer app has an existing `speech_app`; it currently registers only `speech fix`; all subgroups are added once at module end; `main()` invokes app. |
| `trans_novel/cli.py:232-236,271-280` | Existing source-file input contract validates a file then derives the existing `state/<book>` `RunStore`. |
| `trans_novel/pipeline/runstore.py:67-118,190-204,404-422,531-542` | Existing mutation contract is full-book lock, state lock, atomic whole-chapter JSON replacement, then JSONL event append. |
| `trans_novel/__main__.py:1-6` | `python -m trans_novel` delegates to same CLI `main()`, including PyInstaller entrypoint intent. |
| `vendor/github.ai.novel.inkos/packages/studio/package.json:18-74` | Vendor UI is a separate Node 22+/pnpm workspace package using Vite, React, TypeScript, Vitest, and Playwright. |
| `vendor/.../packages/studio/vite.config.ts:6-34` | Vendor development mode uses Vite on port 4567 and proxies `/api` to a separate localhost service. |
| `vendor/.../packages/studio/playwright.config.ts:1-36` | Vendor E2E starts dedicated frontend/backend ports and runs browser tests serially. |

### Current Command Gap

- The requested spelling `uv run trans-novel speech web <source-file>` corresponds to a new child command under existing `speech_app`; no `web` child exists today. Current child is `fix` only (`trans_novel/cli.py:2536,3873`).
- Existing `speech fix` already supplies source-file validation, state resolution, locking, atomic write, and event logging mechanics relevant to a service boundary (`cli.py:2555-2559,2587-2614,2679-2698`).

### Static TypeScript Build and Asset Location

- Vendor Studio is an observable Vite reference, not a root dependency. It declares `dev`, `build:client` (`vite build`), `test` (`vitest run`), `test:e2e` (Playwright), and `typecheck` commands (`vendor/.../packages/studio/package.json:18-31`). Its `index.html` is Vite entry HTML that mounts `/src/main.tsx` during development (`vendor/.../packages/studio/index.html:1-12`).
- Official Vite documentation: production build defaults to `dist`; files in `<root>/public` are served at `/` during development and copied unchanged to the root of `dist`; `base` controls public asset URL prefix independently of development host/port. [Vite build/static assets](https://vite.dev/guide/static-deploy.html), [Vite assets](https://vite.dev/guide/assets.html), [Vite configuration](https://vite.dev/config/).
- Root Hatch configuration currently ships only `trans_novel` package (`pyproject.toml:69-70`). Hatch documentation states `force-include` maps a source directory into a target path in a wheel, including recursive directory contents. [Hatch build configuration](https://hatch.pypa.io/latest/config/build/).
- **[INFERRED, HIGH]** `./frontend` can remain TypeScript source/build workspace while its built static output must be shipped from a Python-package path to be available to an installed wheel/PyInstaller runtime. A package-internal static target (for example, below `trans_novel/`) is compatible with root wheel selection; a root-only `frontend/dist` is not included by current configuration. This is packaging inference based on current `[tool.hatch.build.targets.wheel] packages = ["trans_novel"]` and Hatch `force-include` behavior.
- **[INFERRED, HIGH]** Development can use Vite's existing demonstrated proxy topology (frontend dev server proxies `/api` to Python service). Packaged/run mode can serve built UI and JSON API from one local origin, avoiding a development-proxy dependency at runtime. These are topology alternatives; current root project has neither one.

### Small JSON API / HTTP Server Options

#### stdlib HTTP

- Python `http.server` provides `HTTPServer`, `ThreadingHTTPServer`, `BaseHTTPRequestHandler`, and `SimpleHTTPRequestHandler`. `ThreadingHTTPServer` is specifically documented as useful when web browsers pre-open sockets; handler subclasses implement HTTP methods. [Python `http.server`](https://docs.python.org/3/library/http.server.html).
- `SimpleHTTPRequestHandler` maps URL paths to files beneath its configured directory. Python docs warn it is not production-recommended, follows symbolic links, and handler response/header APIs presume sanitized input. The docs demonstrate binding to `127.0.0.1` to restrict listening to localhost. [Python `http.server` security and bind option](https://docs.python.org/3/library/http.server.html#security-considerations).
- `socketserver` documents context-managed server closure, `serve_forever()`, `shutdown()`, `server_close()`, and thread shutdown settings. `shutdown()` must run from a different thread than `serve_forever()` or it deadlocks. [Python `socketserver`](https://docs.python.org/3/library/socketserver.html).
- **[INFERRED, HIGH]** Current known service scope is finite static assets plus a small JSON read/save surface backed by existing RunStore calls; no repository evidence requires routing middleware, database/session integration, async streaming, auth, or external deployment. Therefore dependency-free stdlib remains sufficient for known scope. A framework has a concrete justification only if later requirements add such capabilities; no such requirement is currently recorded.

#### Framework addition

- No Python web framework appears in root dependency declarations (`pyproject.toml:7-28`). No existing root code uses HTTP server classes or a framework (repository search found only localhost URLs for LLM provider clients).
- MDN explains that a JSON client-server API may return dynamic data rather than HTML and that server frameworks primarily simplify URL-to-handler routing and common server concerns. [MDN client-server overview](https://developer.mozilla.org/en-US/docs/Learn_web_development/Extensions/Server-side/First_steps/Client-Server_overview).
- **[INFERRED, HIGH]** Adding a framework changes root runtime dependencies and package surface without a presently observed framework-only need. This is an evidence-based scope conclusion, not a claim that frameworks cannot implement the service.

### Frontend Choice: React/Vite vs Vanilla TypeScript

| Option | Observed supporting evidence | Consequence for this task [INFERRED] |
|---|---|---|
| React + Vite | Vendor has a fully configured React 19/Vite/TypeScript implementation with strict TS, Vitest, and Playwright (`vendor/.../package.json:33-73`, `tsconfig.json:1-24`, `playwright.config.ts:1-36`). Vite is not installed at root. | [HIGH] Supports component/state decomposition for current dense review list, dirty batch state, filters, selection controls, and dialogs described in task research. Requires a new root `frontend` Node workspace/dependency lock and a build artifact handoff into Python packaging. Vendor code/dependencies cannot be treated as root-project dependencies. |
| Vanilla TypeScript + Vite | Vite supports TypeScript build/static output independent of React (official Vite docs above). Root frontend is required to be TypeScript, but no framework is mandated. | [HIGH] Avoids a UI framework runtime while retaining Vite build/dev capability. Stateful row editing, filtering, focus handling, modal lifecycle, and view updates are implemented directly by application code. |

- **Recommendation [INFERRED, MED]**: Use React + Vite for the user-approved dense interactive review surface, but keep Python service dependency-free stdlib for currently known static-file and JSON endpoints. Evidence: this repository already vendors a mature React/Vite local-studio toolchain and task UX requires concurrent list/filter/selection/dirty/dialog state; repository evidence exposes no web-backend capability that needs a Python framework. This is planning inference, not implementation.

### Local Binding, Browser Launch, and Shutdown

- Binding a server to exact `127.0.0.1` is documented Python localhost-only binding (`http.server` docs above); binding to empty host is documented in the same source as a listen-on-all-interfaces example and does not meet the stated local-only constraint.
- `webbrowser.open_new_tab(url)` opens a URL in a new tab when possible and returns a boolean success result; the module may block on Unix without an available graphical browser. [Python `webbrowser`](https://docs.python.org/3/library/webbrowser.html).
- **[INFERRED, HIGH]** Automatic browser open belongs after a successfully bound server has an actual address/port. Browser-open failure is distinguishable from server startup because `webbrowser` reports a boolean.
- **[INFERRED, HIGH]** CLI foreground lifetime can be defined around server `serve_forever()` and terminate through normal interruption; `server_close()` releases listener resources. This follows stdlib server lifecycle documentation. Threading behavior must be explicit if `ThreadingHTTPServer` is selected, per `socketserver.ThreadingMixIn` docs.

### API Boundary and Testability

- HTTP semantics distinguish retrieval (`GET`) from changes carried in a request body (`POST`/`PUT`); URL parameters are not appropriate for mutable update data. [MDN HTTP methods and requests](https://developer.mozilla.org/en-US/docs/Learn_web_development/Extensions/Server-side/First_steps/Client-Server_overview).
- **[INFERRED, HIGH]** A minimal boundary can be classified without new persistent data: static `GET /`; JSON `GET` reads derived from current manifest/chapter/analysis; JSON mutation submits selected segment/speaker changes to the existing RunStore transaction pattern. The endpoint path names and request/response schemas are not currently defined by repository code.
- **[INFERRED, HIGH]** Service tests can use existing temporary `RunStore` fixtures and `typer.testing.CliRunner` conventions from `tests/test_speech_fix_cli.py:25-325`; HTTP-level tests can bind an ephemeral port (`0` is documented by `socketserver` examples) and assert JSON/status plus resulting chapter/event state. This remains a test-shape inference.
- Vendor tests demonstrate TypeScript unit-test configuration (`vitest.config.ts:1-25`) and browser E2E lifecycle against dedicated ports (`playwright.config.ts:17-35`), but root does not currently own a Node test runner.

## Caveats / Not Found

- No `frontend/` directory, root `package.json`, root Node lockfile, static asset package directory, HTTP service, or API schema exists now.
- Root does not declare Vite, React, Playwright, Vitest, or any Python web framework. Vendor's Node >=22/pnpm >=9 contract is isolated under `vendor/github.ai.novel.inkos/` (`vendor/.../package.json:26-40`).
- `http.server` docs explicitly position it as non-production and identify symlink/header-handling concerns. This task's stated localhost-only, single-user service is a different deployment context; public exposure is not researched or supported.
- No existing code establishes a port selection policy, browser-open error UX, CORS policy, or Ctrl+C console wording.
