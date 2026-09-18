# Research: InkOS Studio TypeScript server, UI, CSS, and test reference

- **Query**: Inspect already-read InkOS Studio TypeScript/server/UI/CSS files and related package/config/test files. Identify build/runtime, server routes/static serving, app/state/components, Tailwind/CSS tokens/layout/responsive patterns, tests, and which patterns are compatible learning references versus incompatible vendor translation-state APIs.
- **Scope**: internal
- **Date**: 2026-09-18

## Findings

### Files Found

| File Path | Description |
|---|---|
| `vendor/github.ai.novel.inkos/package.json` | Root workspace engine and recursive script declarations. |
| `vendor/github.ai.novel.inkos/packages/studio/package.json` | Studio package build, development, test, runtime, and dependency declarations. |
| `vendor/github.ai.novel.inkos/packages/studio/vite.config.ts` | React/Tailwind Vite configuration and development API proxy. |
| `vendor/github.ai.novel.inkos/packages/studio/src/api/index.ts` | Studio API process entry; finds/builds `dist/` then starts static/API service. |
| `vendor/github.ai.novel.inkos/packages/studio/src/api/server.ts` | Hono server, JSON API routes, CORS/error handling, and production static SPA delivery. |
| `vendor/github.ai.novel.inkos/packages/studio/src/main.tsx` | React client entrypoint. |
| `vendor/github.ai.novel.inkos/packages/studio/src/App.tsx` | Root app, startup gate, shell, page routing, theme and session hooks. |
| `vendor/github.ai.novel.inkos/packages/studio/src/hooks/use-hash-route.ts` | Typed hash-route parsing and client navigation state. |
| `vendor/github.ai.novel.inkos/packages/studio/src/hooks/use-api.ts` | JSON fetch, error decoding, data hook, and selected API invalidation rules. |
| `vendor/github.ai.novel.inkos/packages/studio/src/hooks/use-theme.ts` | Theme local-storage and timed light/dark preference resolution. |
| `vendor/github.ai.novel.inkos/packages/studio/src/hooks/use-colors.ts` | Shared Tailwind utility-class groups. |
| `vendor/github.ai.novel.inkos/packages/studio/src/store/preferences/store.ts` | Zustand local preference store with local-storage fallback. |
| `vendor/github.ai.novel.inkos/packages/studio/src/pages/TranslationManager.tsx` | Vendor translation project UI: upload/create/run/export/list/detail preview. |
| `vendor/github.ai.novel.inkos/packages/studio/src/index.css` | Tailwind imports, semantic color/font tokens, dark mode, focus, visual/layout helpers. |
| `vendor/github.ai.novel.inkos/packages/studio/vitest.config.ts` | Unit-test resolution and timeout configuration. |
| `vendor/github.ai.novel.inkos/packages/studio/playwright.config.ts` | E2E server setup and browser test configuration. |
| `vendor/github.ai.novel.inkos/packages/studio/src/hooks/use-api.test.ts` | Unit tests for URL construction, error decoding, and invalidation paths. |
| `vendor/github.ai.novel.inkos/packages/studio/src/hooks/use-hash-route.test.ts` | Unit tests for hash route parsing and encoding. |
| `vendor/github.ai.novel.inkos/packages/studio/src/App.test.ts` | Unit tests for pure startup/routing helper functions. |
| `vendor/github.ai.novel.inkos/packages/studio/e2e/validation.spec.ts` | Playwright smoke assertion using `data-testid`. |

### Code Patterns

#### Build and runtime

- Workspace root requires Node `>=22.0.0` and pnpm `>=9.0.0`; recursive `build`, `test`, `lint`, and `typecheck` scripts are declared in `vendor/github.ai.novel.inkos/package.json:26-40`.
- Studio is ESM (`"type": "module"`) and publishes `dist/`, with separate client/server builds: `vite build` and `tsc -p tsconfig.server.json` (`vendor/github.ai.novel.inkos/packages/studio/package.json:5-11,18-31`).
- Studio client dependencies include React 19, Vite 6, Tailwind 4, Hono, Zustand, Vitest, and Playwright (`vendor/github.ai.novel.inkos/packages/studio/package.json:33-73`).
- Development runs Vite on port 4567 and TypeScript API server on 4569, with a shell `kill` cleanup clause (`vendor/github.ai.novel.inkos/packages/studio/package.json:22-24`).
- Vite enables React and Tailwind plugins and defines `@` as `src` alias (`vendor/github.ai.novel.inkos/packages/studio/vite.config.ts:1-12`). It proxies `/api` to API port 4569 and has explicit unbuffered forwarding for SSE events (`vite.config.ts:13-32`).
- API process entry resolves project root from positional argument, `INKOS_PROJECT_ROOT`, or process cwd and resolves port from `INKOS_STUDIO_PORT` with 4567 fallback (`src/api/index.ts:7-14`). If `dist/index.html` is absent, it runs `npx vite build`; then it calls `startStudioServer(root, port, { staticDir: distDir })` (`src/api/index.ts:16-30`).

#### Server and static delivery

- `createStudioServer` applies CORS to all paths and returns structured JSON for typed `ApiError` exceptions. Other unexpected errors are logged and returned as `{ error: { code: "INTERNAL_ERROR", ... } }` with 500 (`src/api/server.ts:2657-2673`).
- Book route middleware validates `:id` for `/api/v1/books/:id` and nested routes before handlers (`src/api/server.ts:2675-2689`).
- Translation routes are discrete resource/action routes:
  - List projects: `GET /api/v1/translations` reads `<root>/translations`, filters safe directory IDs, loads manifests, sorts, and returns summaries (`src/api/server.ts:6313-6340`).
  - Upload: `POST /api/v1/translations/upload` consumes `{ filename, dataUrl }` (`server.ts:6342-6346`).
  - Create: `POST /api/v1/translations/create` validates file and language fields, then creates a vendor project (`server.ts:6348-6374`).
  - Detail: `GET /api/v1/translations/:id` validates ID, loads vendor manifest/report and merges source/translated chapter segments into `{index, source, target, notes}` (`server.ts:6376-6411`).
  - Run: `POST /api/v1/translations/:id/run` instantiates an LLM translation model and calls vendor translation execution (`server.ts:6413-6445`).
  - Export: `POST /api/v1/translations/:id/export` delegates to vendor export writer (`server.ts:6447-6458`).
- Production server combines API and built SPA in one Hono process. When `staticDir` is given, `/assets/*` serves files from it with a small extension→MIME map; non-API paths return preloaded `index.html`, while `/api/v1/*` falls through as not found (`src/api/server.ts:6603-6648`). It starts via `serve({ fetch: app.fetch, port })` and logs `http://localhost:<port>` (`server.ts:6651-6652`).

#### App, client state, and components

- Root app imports eager page components and lazy-loads `FlowView` and `FilmWizard` through React `lazy`/`Suspense` (`src/App.tsx:1-34`).
- App tracks hash route, SSE, theme, i18n, startup project fetch, and language-selection gate (`src/App.tsx:56-90`). It maps `theme === "dark"` to `document.documentElement.classList.toggle("dark", isDark)` (`App.tsx:77-79`).
- App has separate loading and configuration-error screens before rendering full application shell (`src/App.tsx:128-175`); shell uses fixed viewport height and overflow-hidden (`App.tsx:176-180`).
- `HashRoute` is a discriminated union. `parseHash` maps `#/translation` to translation page, decodes route IDs, and defaults unknown routes to dashboard (`src/hooks/use-hash-route.ts:3-67`). `setRoute` writes React state first, then updates location hash only if it differs (`use-hash-route.ts:94-116`).
- `useApi` normalizes relative route paths under `/api/v1`, fetches JSON, extracts structured error messages, retains `{data, loading, error}`, and refetches after a browser custom invalidation event (`src/hooks/use-api.ts:4-18,68-174`). `postApi`/`putApi` issue JSON requests then invalidate a fixed set of relevant resource paths (`use-api.ts:176-194`).
- Theme is `light | dark`; initial resolution prefers `inkos:studio:theme` local storage, otherwise selects light from 06:00–17:59 and dark outside it. Storage exceptions retain in-memory state (`src/hooks/use-theme.ts:3-74`).
- Preference store uses Zustand and isolates storage access behind a helper that returns null outside browser or on storage failure (`src/store/preferences/store.ts:1-45`).
- `TranslationManager` declares local interfaces for its vendor translation list/detail/action payloads, fetches list with `useApi("/translations")`, manages local selected project/detail/form/busy state, and fetches detail when selected ID changes (`src/pages/TranslationManager.tsx:8-67,124-167`). It sends upload/create/run/export requests through `fetchJson` and refreshes list/detail after relevant actions (`TranslationManager.tsx:169-248`).

#### Tailwind, CSS tokens, layout, and responsiveness

- Global stylesheet imports Tailwind, Tailwind animation utilities, and shadcn Tailwind stylesheet; it enables `.dark` custom variant (`src/index.css:7-12`).
- `@theme inline` maps semantic color, radius, font, and shadow CSS variables into Tailwind token names (`src/index.css:14-50`). Light uses warm-paper values and dark uses deep-blue/amber values, expressed as OKLCH custom properties (`src/index.css:52-128`).
- Body uses semantic background/foreground variables, fixed radial background, and 0.5s color/background transition (`src/index.css:130-141`). Global `:focus-visible` has ring outline and offset (`src/index.css:195-199`).
- `useColors` centralizes string utility groups for cards, inputs, buttons, tables, errors, and status text (`src/hooks/use-colors.ts:3-27`).
- Translation manager uses page-level grid: one column until `xl`, then `420px` left panel plus flexible right panel (`src/pages/TranslationManager.tsx:278-279`). Project cards switch from one column to two at `md` (`TranslationManager.tsx:375-388`); chapter selector switches at `md` (`TranslationManager.tsx:412-425`).
- Segment preview constrains vertical scroll with `max-h-[560px] overflow-auto`, stacks source and target below `lg`, then displays two columns at `lg`. Target gains a left divider at `lg`, otherwise top divider (`src/pages/TranslationManager.tsx:436-451`).
- Preview source/target strings preserve line breaks with `whitespace-pre-wrap`; report uses bounded scroll with `pre` and `whitespace-pre-wrap` (`TranslationManager.tsx:439-459`).

#### Tests

- Studio unit-test command is `vitest run`; `vitest.config.ts` includes `src/**/*.test.ts`, disables file parallelism, and sets 30-second timeout due to large `server.ts` transform time (`package.json:29`, `vitest.config.ts:18-24`).
- `use-api.test.ts` asserts path prefixing, structured and plain error behavior, and selected invalidation paths (`src/hooks/use-api.test.ts:1-95`).
- `use-hash-route.test.ts` tests parsing/encoding of typed route values, URL decoding, and unknown-route fallback (`src/hooks/use-hash-route.test.ts:1-137`).
- `App.test.ts` tests exported pure helpers for active-book detection, creation route detection, and startup gate decision (`src/App.test.ts:1-33`).
- `server.test.ts` imports Node temporary-directory filesystem helpers and Vitest mocks for server collaborators; it defines a mock `StateManager` exposing route-level state methods (`src/api/server.test.ts:1-6,200-249`).
- Playwright E2E runs one worker against dedicated ports 4580/4581, starts Vite and API processes with deterministic LLM stub, and captures screenshots only on failure (`playwright.config.ts:3-35`). Validation smoke test visits a hash route then finds stable `data-testid` values (`e2e/validation.spec.ts:1-11`).

### Compatible Learning References

- [KNOWN, HIGH] Separate client build and server build scripts, development API proxying, and optional bundled static delivery are observed vendor packaging/runtime patterns (`package.json:18-31`; `vite.config.ts:13-32`; `src/api/index.ts:16-30`; `src/api/server.ts:6603-6652`).
- [KNOWN, HIGH] Typed route parsing, pure routing/startup helpers, API JSON/error normalization, local UI state for pending actions, and test patterns are client-architecture references independent of vendor translation storage (`src/hooks/use-hash-route.ts:3-124`; `src/hooks/use-api.ts:11-194`; `src/App.tsx:39-54`; related `*.test.ts`).
- [KNOWN, HIGH] Semantic CSS-variable tokens, Tailwind responsive grid utilities, bounded scrolling preview panes, `whitespace-pre-wrap`, and focus-visible styling are presentation references independent of backend state (`src/index.css:14-50,195-199`; `TranslationManager.tsx:278-279,436-459`).
- [KNOWN, HIGH] Explicit busy/error/status component state and screen-level loading/error gates are observed interaction patterns (`TranslationManager.tsx:128-140,169-248,368-373,466-469`; `App.tsx:128-175`).

### Incompatible Vendor Contracts

- [KNOWN, HIGH] InkOS server uses `<root>/translations` directory entries, `loadTranslationManifest`, vendor chapter files, upload data URLs, execution model creation, and translation exports (`src/api/server.ts:6313-6458`). These are not `trans_novel` `RunStore` state contracts.
- [KNOWN, HIGH] Vendor translation UI payloads name translation project fields such as `projectId`, `sourceLanguage`, `targetLanguage`, `manifest`, `report`, `target`, and `notes` (`src/pages/TranslationManager.tsx:10-67`). They do not represent `trans_novel` chapter/segment speaker review state.
- [KNOWN, HIGH] Vendor route set changes persisted vendor translation projects through upload/create/run/export actions; it does not define a batch speaker review endpoint or explicit draft-save representation (`src/api/server.ts:6342-6458`; `TranslationManager.tsx:169-248`).
- [KNOWN, HIGH] Vendor identifier validation and filesystem root assumptions are based on InkOS `isSafeBookId` and project directories (`src/api/server.ts:2675-2689,6313-6404`), not `trans_novel` RunStore book resolution and locking.

### Related Specs

- `.trellis/spec/backend/index.md` — backend package specification entry point.
- `.trellis/tasks/09-18-local-review-web-ui/prd.md` — current task requirements and vendor read-only constraint.

## Caveats / Not Found

- No dedicated `TranslationManager.test.tsx` or similarly named translation page unit test was found under `vendor/github.ai.novel.inkos/packages/studio/src/`; discovered test coverage is generic hooks/app/server and feature-specific files listed above.
- This report records vendor behavior only. It does not establish a shared API, state schema, dependency choice, or implementation commitment for `trans_novel`.
