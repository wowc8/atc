# Remove ATC budget functionality, retain token telemetry

## Decision

Remove ATC project budget UI, REST routes, configuration, error codes, background
enforcement, and Tower budget event gating. There is no budget CLI command in this
baseline; `atc tower tokens` remains supported. Keep CPU/RAM/concurrency guards and
provider-native context/output limits: these are not ATC spend budgets.

Token tracking is explicitly not removed. Keep provider collectors, the shared
usage recorder, usage events/source offsets, session counters, CLI token reporting,
usage WebSocket updates, the Usage page and every usage API route.

## Compatibility

Do not rewrite historical migrations or delete any user data. `project_budgets`,
its dataclass/storage helpers, and backup import/export remain for inert legacy
round-tripping only. No runtime consumer uses their limit/status values. Historical
notifications remain readable. Legacy YAML `budget` configuration is discarded on
load so existing installs can upgrade without validation failures; it is no longer
returned as an editable setting. Removed budget routes return 404.

Do not auto-resume existing paused sessions: their pause may have been intentional,
and the persisted status does not reliably identify its cause.

## Verification

Focused regressions exercise legacy warning/exceeded rows and events without spawn
blocking, token recording above a legacy limit without session pausing, migration
reopen preserving old rows and usage, removed route responses, retained usage
summary/history API responses, and ignored legacy configuration. Existing recorder,
provider sync, token CLI, frontend usage charts, and console tests remain applicable.
Native desktop validation is not implied by frontend unit tests/builds.

### Executed evidence

Continued the existing removal diff rather than restarting it. Fixed the unfinished
LeaderConsole regression's undefined props/API references and removed remaining
current codebase-map claims about budget gating/services. Historical design logs
and SQL migrations remain unchanged.

- Focused backend suite: `292 passed, 1 warning in 7.52s`. Covered
  `test_budget_removal`, `test_section15`, `test_domain_errors`,
  `test_orchestration_errors`, `test_tokens`, `test_usage_recorder`,
  `test_codex_usage`, `test_codex_usage_runtime`, `test_backup`, `test_db`,
  `test_models`, `test_tower_controller`, `test_tower_monitoring`,
  `test_orchestration_service`, `test_orchestration_router`,
  `test_orchestration_idempotency`, and `test_deploy` under `tests/unit/`.
  The warning is Starlette's existing httpx TestClient deprecation.
- Focused Vitest: `5 passed (5)` files, `40 passed (40)` tests, `Duration 661ms`.
  Covered LeaderConsole, SettingsPane, TowerConsole, UsagePage, and AppContext.
  Node emitted a localStorage experimental warning; a non-silent initial run also
  emitted React act warnings. The initial incomplete regression failed before its
  undefined references were corrected; the final focused run passes.
- `npm run build`: TypeScript and Vite passed; `1025 modules transformed`,
  `built in 1.32s`. Vite warns about the existing large bundle size.
- Ruff on changed Python files: two existing findings (`UP042`, `N818`) in
  orchestration/errors.py, reproduced against HEAD; no new findings.
- Focused `mypy --strict`: `35 errors in 16 files (checked 5 source files)`.
  A temporary HEAD source snapshot produces the identical normalized error set
  (including missing PyYAML stubs); no new errors. No baseline worktree was changed.
- Browser e2e and native desktop tests were not run, and no live ATC instance or
  running agent was used. Generated `frontend/tsconfig.tsbuildinfo` is excluded.
