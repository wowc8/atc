# Feedback389: idle WebSocket drain and packaged Quit

## Source and tests

Continues parent-workspace `evidence/restore-webview/custom-cmdq/feedback389-final.md`; original failed verdict preserved. Existing ordinary Settings acceptance was not repeated.

- WebSocket admission now counts setup and processing of each received frame, releases accounting while waiting for input, and re-enters the sticky fence before delivering a frame. HTTP/runtime ownership and canonical lease checks are unchanged.
- Preserved existing native custom Quit menu/Cmd-Q route through preventable `ExitRequested`, rather than Cocoa's direct terminate action.
- Verified project interpreter and pytest module; independently verified packaging interpreter `/private/tmp/atc-sol-package-venv/bin/python` and pytest module.
- Packaging-venv maintenance suite: **81 passed**, including idle drain, post-fence refusal, active frame processing, disconnect/exception/cancellation cleanup, existing nesting/detached-task ownership tests.
- Native library suite with explicit packaging-venv PATH, direct test binary and serial execution: **74 passed**. Initial cargo-launched suite selected macOS Python 3.9 for subprocess fixtures and failed; corrected full run passed. Existing `sitecustomize` warning about missing `hermes_constants` is environmental.
- Ruff on changed Python implementation/tests and `git diff --check`: passed.

## Build and acceptance

Inspected existing fixed-sidecar build log: PyInstaller completed arm64 artifact successfully, ad-hoc signed, at 12:33:50 PST. Rebuilt frontend and native app using pinned `@tauri-apps/cli@2.13.1`; ad-hoc signing only, updater artifacts disabled, no notarization credentials. `cargo tauri` was absent; pinned npm CLI succeeded. Package log `/tmp/atc389-finish-package.log`.

Fresh packaged ordinary **Cmd-Q**: native 46489, bootloader 46501, worker 46503 exited naturally, native returncode 0; isolated tmux 47740/pane 47741 removed; port 8420 listener gone; config and user-data hashes unchanged; database retained.

Fresh packaged **Quit ATC menu selection**: native 47940, bootloader 47944, worker 47946 exited naturally, returncode 0; isolated tmux 47956/pane 47957 removed; port 8420 listener gone; config and user-data hashes unchanged; database retained.

Raw acceptance evidence and retained disposable homes: `evidence/feedback389-packaged/`. Script `evidence/feedback389_packaged_quit.py` uses genuine System Events keyboard/menu events, never a helper shutdown command or signal to achieve success. The first two short startup runs showed HTTP dashboard traffic but did **not** establish an open `/ws`; they were not counted as connected-WebSocket acceptance.

### Connected automatic dashboard WebSocket: PASS on both routes

A 12-second dashboard settle established the real automatic `/ws` connection (no synthetic socket or Inspector injection):

- **Cmd-Q dashboard run:** native 48400 → bootloader 48404 → worker 48406; isolated tmux 48410/pane 48411. Backend records `WebSocket /ws [accepted]`, `connection open` before shutdown, sockets snapshot captures established WebKit connection; AX captures the ordinary Dashboard. Natural exit 0, all three processes gone, tmux absent, 8420 free, config/user-data hashes unchanged, DB retained.
- **Quit ATC menu dashboard run:** native 48489 → bootloader 48493 → worker 48495; isolated tmux 48499/pane 48500. Pre-Quit backend log records accepted/open automatic `/ws` and state records `dashboard_websocket_open: true`. Same natural exit 0 and full cleanup/preservation invariants pass.
- All retained fixture databases return SQLite `integrity_check: ok`. Artifact/source hashes and DB results are in `feedback389-packaged/provenance.json`; sidecar hash changes during bundle ad-hoc re-signing are expected.
- During connected-socket shutdown the existing hub logs `MaintenanceRefused: maintenance_admission_fenced` from the guarded receive when Uvicorn disconnects it. This is conservative post-fence refusal, not a failed Quit: finalizers complete and managed processes exit naturally. No ownership/lease bypass or forced success.
- Final harness defaults to 12 seconds and requires accepted/open dashboard transport in its success verdict. Raw fixture homes are local only; published evidence excludes full process-environment inventories and SQLite data.

## Owned failed-fixture cleanup

Rechecked worker 44302 cwd/environment against exact `custom-cmdq/fresh-home2`, isolated `/tmp/atc389-diagnose-fresh`, ancestry native 44295 → bootloader 44300 → worker 44302. SIGTERM to worker allowed graceful finalizers, then terminated only the proved-owned native. All three PIDs disappeared, exact isolated tmux reported no server, port 8420 listener absent. This is cleanup, not Quit acceptance. Raw cleanup `/tmp/atc389-finish-cleanup-{before,after}.txt`.

No production access, keys, release, merge or global tmux cleanup.

## Publication and main393 reconciliation

Merged verified main `4bcc2e874a085e78a1886a46dbfa77def47abfdf` without conflicts, preserving author head `97133d4f7dceea232986dacf9e1526370af86291`; merge source head `0c2b8068b6a70b666aa57d68b0ddc369d31061ae`. No manual source resolutions. Reconciled native contract suite: **71 passed**; desktop cargo check passed; Settings frontend suites **23 passed**. Expanded Python suite passed with explicit checkout PYTHONPATH; exact count/log in `feedback389-reconcile/python-corrected.log`. Initial packaging-venv pytest loaded stale site-packages backend and stalled after 21 passes; interrupted it, retained diagnostic log, corrected source path. Initial frontend path filter matched no tests; corrected named filter passed. Ruff changed Python sources/tests and diff-check passed.

Last strict connected-dashboard Cmd-Q fixture: native 48607 → bootloader 48611 → worker 48613; isolated tmux 48617/pane48618. Natural exit0, open dashboard transport, cleanup/data retention all passed. Fresh publication readback checks every retained fixture PID/tmux plus port8420 and SQLite integrity: `feedback389-packaged/publication-cleanup.json`. No owned fixture processes remain.

Published historical ordinary Settings AX, two typed inventories, original baseline/staged hashes, and original failed Quit verdict in `feedback389-settings/`. Inventory boot IDs differ, generation/instance stable, runtime_enabled=false and activation_allowed=false; not_checked/not_configured/external_not_checked semantics preserved. This is earlier ordinary-button evidence, not a repeat on the merged bundle, and not newly visually inspected screenshots. Original Quit failure remains explicit; later fixed packaged Quit evidence is separate.

Packaged acceptance provenance remains author source97133d4, NOT a rebuilt main393 bundle. Independent exact-published-head source review and assessment of this reconciliation/native-acceptance gap are required before merge. PR stays draft; no release or enablement. Fixture homes/full process inventories/SQLite data remain local, excluded from publication; useful raw artifacts have SHA256 manifest.
