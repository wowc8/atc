# PR #347 independent validation — Sol

## Reviewed source

PR: https://github.com/wowc8/atc/pull/347

Head: `624fa2269091c5550e9e1651a0a2b2ecebf0290e`; base: `c4674cafe8ca57c36001fcaf9adccaff62f9fe28`.

Independent diff review: no blocking findings. Settings removes provider selection and Claude/OpenCode fields; retains Codex command, tmux, helper visibility/audit and status. Settings sends only command/tmux fields, never `default` or switching events. Backend restart/replacement remains gated on an explicit changed default. Saved legacy defaults are preserved and warned about, not converted. Project creation explicitly submits `codex` without loading provider choices. No usage collectors, history, migrations or Usage paths are changed. Internal compatibility APIs/adapters intentionally remain; this is not API-level provider prohibition. Legacy global defaults can still govern runtime until explicit offline migration as documented.

## Pre-merge results

- Actual Playwright Chromium: **21/21 passed**. All REST and application WebSockets mocked; Vite at `127.0.0.1:5187`. No live backend, agents, provider execution, native desktop or production-data verification.
- Settings: no provider selector/Claude/OpenCode configuration fields; Codex command/tmux present and saved with narrow payloads; both `claude_code` and `opencode` warnings; no default write, switch event or Settings-triggered start/stop/restart. Legacy labels may appear intentionally in warnings/read-only status.
- Create Project: no provider selector; mocked POST explicitly submits `codex` even when fixture global default is legacy.
- Baseline: Dashboard → Project/Leader → Usage → Context → Dashboard. Retained token totals (12k/1.2M), nonempty chart, 30d/90d requests and mocked Codex sync. Tower present on workflow routes, absent on Usage/Context; no budget tab/endpoints.
- Full frontend suite: **210/210** (26 files); focused Settings/CreateProject: **5/5**. `npm run build` passed.
- Focused backend tests: **28/28** using explicit `PYTHONPATH=src`: release defaults, usage recorder, Codex usage and Codex usage runtime.
- Browser console/page errors, failed requests, HTTP errors and unhandled mock paths: **none**.
- Eight screenshots inspected programmatically using macOS Vision OCR; route content and pixel dimensions recorded in `premerge/screenshot-inspection.json`. No blank/loading-only captures cited.

## Reproduction

From repository root, install frontend deps with `npm ci` under `frontend`, then run the tracked Vite command under `frontend`:

```sh
npm run dev -- --host 127.0.0.1 --port 5187 --strictPort
```

In a separate terminal at repository root:

```sh
node test-results/pr347-sol/smoke.mjs
PHASE=postmerge node test-results/pr347-sol/smoke.mjs
swift test-results/pr347-sol/inspect-screenshots.swift test-results/pr347-sol/premerge/*.png
PYTHONPATH=src /path/to/venv/bin/python -m pytest -q tests/unit/test_codex_release_defaults.py tests/unit/test_usage_recorder.py tests/unit/test_codex_usage.py tests/unit/test_codex_usage_runtime.py
```

## Investigated caveats

- First assertion draft incorrectly counted the earlier baseline navigation's mocked `/tower/start` as a Settings action. Fixed by scoping the no-restart assertion to requests beginning at Settings open; rerun green. No live requests occurred.
- Fresh dependency installation was required. Vite's initial dependency scan encountered an existing standalone terminal-history fixture referencing not-yet-generated `.vite/deps` files. Application HTTP and Chromium route tests subsequently passed without browser warnings/errors. This unrelated fixture is not part of this acceptance scope.
- npm reports 25 dependency vulnerabilities (1 low, 11 moderate, 13 high); no dependency change was made in this PR. Existing React act/canvas/localStorage unit warnings, FastAPI testclient deprecation and >500kB bundle warning remain non-failing.
- GitHub reports no status checks for this PR; local tests are evidence, not a claim of CI approval.
- No release/tag, visibility/publicity change, packaged/native app test, live-agent interruption or restart performed.

Evidence is published on a separate evidence branch, not added to product main.

## Merge and post-merge completion

Squash merge verified via GitHub PR state and freshly fetched `origin/main`: **`ff7f7c6fe5d76dd67af9d55e8ef5d6ae10817686`**, merged 2026-11-29T19:51:50Z. The merged source tree is identical to reviewed `624fa226` (`git diff 624fa226 ff7f7c6 --stat` empty).

With this worktree detached at fetched main, reran:

- Actual Chromium acceptance: **21/21 passed**, same changed-behavior and baseline checks, all REST/application WS mocked. `postmerge/report.json`: no console/page errors, failed requests, HTTP errors or unknown contracts.
- Full frontend suite: **210/210**, 26 files. See `postmerge-frontend-tests.log`.
- Backend focused defaults + usage suite with `PYTHONPATH=src`: **28/28**. See `postmerge-backend-tests.log`.
- Production TypeScript/Vite build: **passed**. See `postmerge-build.log`.
- Eight post-merge screenshots inspected with Vision OCR and checked for route-specific content; `postmerge/screenshot-inspection.json`.

The tracked Vite process was terminated and port **5187 verified clear**. Generated tracked `frontend/tsconfig.tsbuildinfo` was restored. Evidence is committed only to `evidence/pr347-sol`; product main remains free of validation artifacts. Local worktree is left on the clean evidence branch so screenshots remain directly accessible. No release/tag/native/live-agent or repository visibility changes.

