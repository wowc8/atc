# Settings and Context simplification

## Decision

Hide unsupported or misleading controls without changing backend behavior or saved
configuration:

- Remove GitHub defaults and project-creation input, dashboard CI badges, and the
  Leader GitHub panel. Do not submit a hidden legacy default organization.
- Remove Leader health guidance, polling, refresh and recovery inspection controls.
- Remove the entire Codex Runtime Settings section, including its configuration
  reads/writes and legacy-provider warning.
- Remove Resource Limits from Settings: those controls are not universally enforced
  and must not imply universal runtime guarantees.
- Keep connection/status and backup controls, terminal hosts and lifecycle actions,
  local repository paths, existing provider configuration, saved integration data,
  and token/usage telemetry intact. Unmounted integration/resource components and
  backend compatibility APIs are not deleted by this frontend-only change.

This supersedes the Settings-surface preservation statements in decisions 019 and
020, not their provider compatibility or telemetry contracts. Existing sessions
are not converted or restarted; configuration migration remains an offline task.

## Context ownership and source truth

The central Context page now explicitly selects scope and owner. Project, Leader,
and Ace scopes require a project; Ace additionally requires an explicit Ace from
that project. Tower uses its current session ID, Leader uses `session_id` rather
than its record ID, and session reads include the selected scope. Missing owners
disable creation and issue no context request; no implicit Tower-project fallback
is allowed. Owner-keyed TanStack queries isolate cached and late responses, and
owner changes reset open entry/create forms. Archived projects remain selectable.

Global context entries (`/context`) and read-only saved Tower memory
(`/tower/memory`, backed by `tower_memory`) are separate sources and labeled as
such. Project and session entries retain the existing CRUD API paths. Queries
poll every five seconds and distinguish loading, errors, missing owners and empty
saved data.

### Read-only saved instruction files (follow-up in this PR)

`GET /api/projects/{project_id}/context-files` reads only `AGENTS.md` and
`CLAUDE.md` directly in that project's persisted absolute `repo_path`.
`GET /api/sessions/{session_id}/context-files` maps a local Tower/Ace to its
session ID, or a Leader to its verified leader record ID, beneath the deployment
SOT staging root. Its bounded `.manifest.json` must match both deployment identity
and session type. Manifest file paths are never read targets; no manifest or
configuration secrets are returned. Remote or ambiguous sessions fail closed.

Reads run off the event loop and pin directories through no-follow file
descriptors at every ancestor. Only platform `/tmp` and `/var` aliases are
canonicalized for macOS; other symlinked roots/ancestors/files and hard-linked
files are rejected. Previews accept regular UTF-8 text without binary control
characters, up to 64 KiB per file (including an extra-byte growth check). Missing,
empty, unavailable, oversized and unsupported files have distinct UI feedback.
There is no arbitrary path parameter, directory enumeration, recursive/whole-home
scan, write endpoint, markdown/HTML execution, or reconstruction of absent files.
The root is the saved project record, not a client-supplied browse path; this is
not a new authorization boundary for the existing local API.

Global context is still saved database entries, not a shared file folder; saved
Tower memory remains a separate database source. Owner-keyed file queries and
component identity isolate late responses; explicit refresh re-reads only that
owner. These are saved-file snapshots, never proof of the current effective agent
prompt. Nested instruction trees, arbitrary additional context files, remote
files, symlink-backed repositories and file editing are deliberately out of scope.

## Validation

From `frontend/`:

```sh
npm test -- src/components/common/__tests__/CreateProjectModal.test.tsx src/components/context/__tests__/ContextHub.test.tsx src/components/leader/__tests__/LeaderConsole.test.tsx src/components/tower/__tests__/SettingsPane.test.tsx src/pages/__tests__/ContextPage.test.tsx
npm run build
# Against an already-running Vite on loopback port 5198:
node settings-context-smoke.mjs
```

Follow-up validation: backend `PYTHONPATH=src python -m pytest
 tests/unit/test_context_files_api.py tests/unit/test_context_api.py -q` passed
93 tests. The file API suite uses real temporary SQLite records and filesystem
files through ASGI HTTP requests. It covers owner isolation, ignored arbitrary
path queries, read-only methods, absent/invalid roots, symlink ancestors/files,
replacement-at-open races, hardlinks, FIFOs, directories, invalid UTF-8/control
bytes, byte limits, empty/unreadable files, invalid manifests, local role mapping,
remote sessions and unknown owners. No production data is used.

Frontend focused tests: 6 files / 35 tests; full frontend suite: 32 files / 236
tests passed. TypeScript/Vite build, targeted ESLint and Ruff checks passed.
Strict mypy passes for the new file reader; the existing context router has four
pre-existing untyped-helper errors. The old context API test file also retains
three unrelated pre-existing Ruff findings. Build emits its large-chunk warning;
full frontend tests emit existing React `act` and canvas-stub warnings, and backend
tests emit Starlette/pytest marker warnings. These are not failed assertions.
ESLint uses `ESLINT_USE_FLAT_CONFIG=false` with the existing `.eslintrc.cjs`.

Browser smoke: 11 named checks passed, 14 screenshots captured, zero page errors,
failed requests, HTTP errors or console errors. The report and screenshots are
under `frontend/test-results/settings-context/` (ignored artifacts); all images
were OCR-checked for meaningful content. Checks cover hidden settings/integration
requests, all dashboard layouts, preserved Leader xterm/Stop, project creation
without GitHub defaults, Global versus saved memory, missing-owner protection,
owner-scoped creation/file isolation, read-only file refresh and all session scopes.

The browser smoke runs the actual React app and xterm with **all REST/WebSocket
traffic intercepted**. Its report includes mock baseline Tower auto-start POSTs,
mock project creation and mock context creation. Real filesystem/backend evidence
comes from the separate ASGI tests, not the browser. Neither validation proves
live agent/provider/tmux behavior or a packaged desktop install. No production
backend/service/data was started or changed; the owned Vite server was stopped.
