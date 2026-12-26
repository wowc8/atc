# PR #395 packaged cold-start / port ownership follow-up

Production acceptance remains **false**. No production install, release, feed change, key provisioning or rotation.

## Diagnosis and bounded owned cleanup
- Read prior full-native log: **68 passed, 4 failed**, not a passing suite. Three failures imported stale installed Python modules; review readiness was also failing. Background process IDs supplied by the handoff were not available in this subagent process registry; logs were read directly.
- Diagnostic generation 2 **and** generation 3 logs both failed the backend's raw non-SO_REUSEADDR bind probe with errno 48. No 8420 listener existed at live inspection. A historical live socket owner was not captured and cannot honestly be assigned retroactively.
- Stranded PID 72019 was proven owned by `/private/tmp/atc-pu-jzvqvfkn`: executable argument plus two open canonical home-lock descriptors. SIGTERM only that PID; verified absence and exact unchanged durable-intent bytes. This is **signal cleanup, not successful Quit**. Original failed root/journal retained.
- Reproduced orderly accepted-socket shutdown/TIME_WAIT on an ephemeral loopback port: non-reuse bind failed errno 48, identical SO_REUSEADDR bind succeeded. This exposes a concrete production preflight false-positive, not evidence that an unrelated backend owned 8420.

## Correction
- Production `atc.api.app` diagnostic preflight now matches Uvicorn SO_REUSEADDR policy. A live listening socket still refuses binding. Removed advice to kill an assumed stale owner. Server's eventual bind remains authoritative (preflight is not a reservation).
- Added real-socket regression tests for TIME_WAIT acceptance and live-owner refusal: **2 passed** with explicit checkout PYTHONPATH. First attempt used the stale installed package and failed collection; corrected before rebuilding.
- Retained dirty per-generation startup stderr and transport expiry/cancellation listener-reuse regression, plus generated signed-install success receipt for rollback.
- Packaged fixture serializes across checkouts with a nonblocking flock, supports explicit frontend-dist, checks retained config/sentinel bytes, and performs a second ordinary launch/private-ready/native Quit cycle before cleanup.
- Rebuilt actual PyInstaller sidecar from this checkout with the source correction. Copied #389 baseline into a disposable new app and replaced only its sidecar, ad-hoc resigned, and generated a full byte manifest. Original #389 provenance app is untouched. This is a **new acceptance artifact**, not the unmodified old artifact.

## Current observed validation
- `ruff check` production app/new tests passed; `git diff --check` passed.
- Exclusive actual Wry update observed: registered prepare/confirmation/stale checks passed, signed install completed generation 2, full candidate bundle byte equality and strict deep codesign passed, health passed, first native Quit exit 0. Ordinary relaunch reached private readiness, but its Quit did **not** finish within 35 seconds: `normal_quit` journal, backend listener and canonical lease remained. Therefore aggregate `complete:false` is correct. Both configs and retained sentinel bytes matched.
- Captured/proved restart fixture PIDs 73749/73753/73755 by their exact executable root, signalled only these, and retained unchanged restart journal/root. This is signal cleanup, not successful restart Quit. Injected rollback run follows exclusively; final result must be read before claiming it passes.

## Scope limits
Programmatic registered IPC is not ordinary Settings confirmation UI acceptance. Loopback signed feed/ad-hoc app is not production HTTPS, Developer ID/notarization, or distribution trust. Full installed-bundle byte equality is checked; home byte preservation covers both configs and an opaque 1024-byte retained sentinel, not byte identity of a legitimately changing live SQLite database.
