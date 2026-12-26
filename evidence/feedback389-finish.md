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

Raw acceptance evidence and retained disposable homes: `evidence/feedback389-packaged/`. Script `evidence/feedback389_packaged_quit.py` uses genuine System Events keyboard/menu events, never a helper shutdown command or signal to achieve success. These first two short startup runs show HTTP dashboard traffic but do **not** yet establish an open `/ws` connection; an explicitly longer dashboard run is in progress. Do not conflate those results with the connected-WebSocket acceptance gate.

## Owned failed-fixture cleanup

Rechecked worker 44302 cwd/environment against exact `custom-cmdq/fresh-home2`, isolated `/tmp/atc389-diagnose-fresh`, ancestry native 44295 → bootloader 44300 → worker 44302. SIGTERM to worker allowed graceful finalizers, then terminated only the proved-owned native. All three PIDs disappeared, exact isolated tmux reported no server, port 8420 listener absent. This is cleanup, not Quit acceptance. Raw cleanup `/tmp/atc389-finish-cleanup-{before,after}.txt`.

No production access, keys, release, merge or global tmux cleanup.
