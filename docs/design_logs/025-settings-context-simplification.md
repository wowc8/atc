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

**Remaining limitation:** these are saved database entries, not a project-file
browser, filesystem scan, deployed instruction-file manifest, or live agent prompt.
The current API does not expose saved deployed AGENTS.md / CLAUDE.md contents or
manifests. The UI states that limitation rather than claiming repository browsing
or reconstructing missing file contents. No filesystem/API expansion is included.

## Validation

From `frontend/`:

```sh
npm test -- src/components/common/__tests__/CreateProjectModal.test.tsx src/components/context/__tests__/ContextHub.test.tsx src/components/leader/__tests__/LeaderConsole.test.tsx src/components/tower/__tests__/SettingsPane.test.tsx src/pages/__tests__/ContextPage.test.tsx
npm run build
# Against an already-running Vite on loopback port 5198:
node settings-context-smoke.mjs
```

Focused tests: 5 files / 30 tests passed, including late previous-owner response
isolation. TypeScript and Vite production build passed. Build emits its large-chunk
warning; Leader tests emit React `act` warnings in two asynchronous start fixtures.
These warnings do not represent failed assertions. Targeted ESLint checks passed
using `ESLINT_USE_FLAT_CONFIG=false` with the repository's existing `.eslintrc.cjs`;
the default ESLint 9 invocation cannot discover that legacy configuration.

Browser smoke: 10 named checks passed, 13 screenshots captured, zero page errors
and zero failed requests. The report and screenshots are generated under
`frontend/test-results/settings-context/` (ignored artifacts). Checks cover hidden
settings and integration requests, all three dashboard layouts, preserved Leader
xterm/Stop, project creation without GitHub defaults, Global versus saved memory,
missing-owner protection, owner-scoped creation/isolation and all session scopes.

The smoke runs the actual React app and xterm with **all REST/WebSocket traffic
intercepted**. The inspected report includes mocked Tower auto-start POSTs, mock
project creation and mock context creation; it is not evidence of live agent,
provider, tmux, backend persistence, real filesystem discovery or production
mutation. No backend or production service was started or changed for validation.
