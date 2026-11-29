## Merged and post-merge verified

PR #348 was squash-merged normally (no admin override) into `main`: **8f1eba58d95720d3d81ce058f4bc3f2e2692b84d**. GitHub reports MERGED at 2026-11-29T21:20:52Z. No status checks were reported; that is not a CI pass.

Freshly fetched main was checked out in the task worktree and verified at the merge commit. Post-merge reruns:
- **25/25 focused backend**: helper settings removal, provider helper contracts/state and token tests.
- **211/211 frontend**, all 26 test files.
- **TypeScript + Vite production build passed** (existing large bundle warning).
- **23/23 Chromium mocked REST/WebSocket assertions**, including changed Settings and baseline Dashboard/Project/Usage/Context/create-project navigation. Inspected report has zero console/page/network/unknown API issues.
- **All eight post-merge screenshots OCR-inspected**, including semantic Settings/Usage checks.

Full-unit qualification remains: HEAD 1217 passed / 9 failed vs pristine base 1215 passed / identical 9 failed with matching exceptions. No new failures, but full suite is not green; see REVIEW.md and paired full-unit logs.

[Durable pre/post-merge evidence branch](https://github.com/wowc8/atc/tree/evidence/remove-helper-settings-sol/test-results/remove-helper-settings-sol)

![Post-merge Settings](https://raw.githubusercontent.com/wowc8/atc/evidence/remove-helper-settings-sol/test-results/remove-helper-settings-sol/postmerge/05-codex-settings.png)

![Post-merge Usage, mocked data](https://raw.githubusercontent.com/wowc8/atc/evidence/remove-helper-settings-sol/test-results/remove-helper-settings-sol/postmerge/03-usage-token-reporting.png)

Owned Vite servers stopped; port 5188 verified clear. Generated tsbuildinfo reverted. No provider/tracking/state/migration changes in this PR; all other pre-existing worktrees preserved. No release, live backend or agent restart/execution performed. Local evidence retained at `/Users/mcole_studio/Repository/atc-remove-helper-settings/test-results/remove-helper-settings-sol/` outside tracked main source.
