# Sol review — remove unused helper settings

Source: 87d0329; base: ff7f7c6.

Independent diff inspection: no blockers. Changes remove the UI-only helper settings section, fetch/save state and types, unused API routes/models and config block. Legacy YAML is ignored without rewrite. No changes to src/atc/providers, src/atc/tracking, src/atc/state or migrations. Runtime helpers/native subagents, audit storage/events and token accounting are not removed. Existing Codex settings behavior is preserved.

Validation:
- Frontend: 211/211 tests; production TypeScript/Vite build passed. Existing React act/localStorage warnings and large-chunk warning remain.
- Focused backend: 25/25 (helper settings, helper contracts/state, tokens). Ruff touched Python files passed; git diff --check passed.
- Chromium mocked REST/WebSocket smoke: 23/23; no console errors, page errors, failed requests or HTTP errors. No backend, native app or real agent execution claimed. Settings-specific lifecycle request assertions start when opening Settings; baseline Tower start is mocked.
- All eight screenshots inspected with macOS Vision OCR; Settings and Usage content checks pass. DOM checks cover absence of removed controls, including below screenshot viewport.
- Full unit suite HEAD: 1217 passed, 9 failed. Exact base ff7f7c6 reproduced: 1215 passed, same 9 failed, same exceptions. No newly failing units.

Pre-existing failures (not fixed by this narrowly scoped removal):
- context_entries migration fixture: sqlite3 OperationalError, missing task_graphs table.
- e2e_wiring cleanup: expected cleanup_deployed_files invocation not observed.
- leader_api (6): five missing get_progress await expectations and one ProgressResponse validation using MagicMock instead of strings.
- session_limit submit goal: failed rather than accepted.

Both complete unit logs are attached in this evidence branch. Full backend suite is NOT green; failure set and exception comparison establish these failures also exist on base. No CI checks reported is not CI passing. No live services restarted and no release performed.
