# PR395 final continuation: generation-bound checkpoints and packaged acceptance

## Scope and source

Continued the existing dirty checkpoint fix atop `f92c6c55150d1949c4a189c60dc5c5bb32214500`; no READFIRST/discovery rerun and no replacement packaged launches. Harvested inherited native/full-test and sequential actual-Wry signed-success/rollback jobs. Production acceptance remains **false**. No production feed, signing-key rotation, release, enablement, or merge performed.

Every backend UUID generation now has its own `database-checkpoint-<generation>.sqlite3`, including ordinary launches. Shutdown requires the current generation's checkpoint. Earlier snapshots remain untouched and duplicate checkpoint creation within the same generation still fails no-clobber. The two-ordinary-HomeLease regression verifies distinct paths, byte retention, and duplicate refusal for both generations.

Updated fixture and Python/Rust assertions for the new filename. Native assertions use the exact backend UUID, not a glob/first matching historical checkpoint. Generated acceptance-only instrumentation preserves first Quit refusal and operation names without logging request bodies.

## Completed packaged results

Curated machine-readable receipts: `feedback395-final-results.json`. Both raw results were inspected after completion; inherited sequential packaged process exited 0. These runs used the dirty production fix and rebuilt frozen backend, not merely base commit f92c6c5. The raw `source_head` is the base commit, not a claim that dirty changes were absent. Source digests accompany curated evidence. Subsequent changes only tightened test assertions and formatted a Python test.

| Predicate | Signed success | Injected rollback |
|---|---|---|
| Aggregate `complete` | true | true |
| Selected native generation | 2 | 3 |
| Verified real webview prepare | yes | yes |
| Unconfirmed/stale install rejected | yes | yes |
| Candidate installed/bundle equality | yes | signed install receipt true; original bundle restored |
| Strict deep codesign | pass | pass |
| Genuine Cmd-Q after transaction | exit 0 | exit 0 |
| Same-home ordinary relaunch/private-ready | true | true |
| Second genuine Cmd-Q | exit 0 | exit 0 |
| First Quit refusal | none | none |
| Exact config.local.yaml/config.yaml/sentinel bytes retained | true | true |
| Maintenance journal remaining | false | false |
| Fixture processes remaining | none | none |
| Backend listener remaining | false | false |
| Home lease released (nonblocking lock check) | true | true |
| Disposable root removed/read back absent | true | true |
| Provenance artifact/production gate source unchanged | true | true |

Rollback is an acceptance-only generation-2 startup refusal after successful signed installation, followed by original full-bundle restoration and generation-3 real frozen-backend readiness. `candidate_files_match=false` is expected on this path, since the original bundle, not the candidate, must remain. It is not partial platform installer failure evidence. Public health alone was not used as proof of ownership.

Frozen acceptance artifact: `/private/tmp/atc395-restart-fixed/ATC.app`, verified against its complete local manifest by each run; preserved. Each successful run removed only its own disposable root after all predicates passed. No signal cleanup was needed for either final run. Prior diagnostic artifacts are intentionally left local; no raw home, database, credentials, or machine inventory is published.

## Validation

- Inherited full native suite: **72 passed**, 0 failed; `packaged-restart-native-final.log` retained locally.
- Final exact-UUID native assertion rerun: **72 passed**, 0 failed; `packaged-restart-native-exact-final.log`. Completed process exit 0; no test assertions weakened.
- Corrected focused Python suite: **12 passed**, 1 existing Starlette deprecation warning; `packaged-restart-python-corrected-final.log`.
- Focused Ruff and `git diff --check`: pass.
- The inherited Python command selected system Python without pytest; preserved separately in `packaged-restart-python-final.log` and superseded by the supported venv run with explicit checkout PYTHONPATH. It was not a product regression.
- Native suite includes an expected child lock-contention traceback in its negative lease test; the test passed.

## Limits and handoff

This is acceptance-only loopback HTTP/ad-hoc signed Wry instrumentation using the existing authorized signer, below production distribution trust. Confirmed install was registered IPC, not ordinary Settings confirmation UI acceptance. No fresh READFIRST, full Python suite, frontend suite, or production acceptance claimed.

Publication targets the existing PR395 branch only; no merge authorized. Source/results commit `ba1429939de1cc1e8195ce0143ce6c0a8e042f23` was pushed and read back identically through `git ls-remote` and the PR head API. PR remains OPEN/DRAFT. Exact source-head check-runs: 0; commit statuses: 0 (GitHub aggregate `pending`, not a failing or passing run). CI absence is **not green CI**. A report/log-only follow-up removes an extra trailing blank line from the published native log; its exact remote-head and CI readback are recorded in the PR comment. Preserve earlier untracked diagnostics and build targets; they are not staged wholesale.
