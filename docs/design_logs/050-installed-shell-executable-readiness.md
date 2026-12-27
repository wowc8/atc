# 050 — Execute the installed native image before backend restart

The real signed updater caller installed and validated the app but never executed
the new shell image. Before attempting cross-shell ownership transfer, require
that exact installed executable to load and report its compiled version.

Inside the existing Lifecycle Applying operation, AFTER unchanged signature
re-verification/install and codesign/plist acceptance, resolve CFBundleExecutable
as a single filename under the canonical bundle Contents/MacOS directory. Reject
escaping paths and symlinks. Launch it with a cleared environment and fixed
`--atc-update-shell-probe` argument. Reuse bounded exact-child/group observation,
output cap and timeout cleanup. The current transaction owner retains its lease;
a failed child/protocol/version receipt enters existing checkpoint rollback.

The binary handles this mode before Tauri startup. It serializes protocol1,
runtime_started=false and the NEW image's embedded Tauri version. Do not use
CARGO_PKG_VERSION: release builds override Tauri config while Cargo stays0.1.0.
Malformed recognized probe arguments exit2, without evaluating startup context.
No home selection, lease acquisition, DB access, backend, webview or secondary
coordinator is introduced. Ordinary arguments preserve ordinary launch behavior.

Tests cover rejection contracts, version/protocol validation, rollback ordering,
and actual copied native binary execution with a release-style1.2.3-rc.4 override,
proving no selected HOME/ATC_HOME/tmux directory was created and the exact process
group exited. The copied debug image is not a signed updater payload or release.

This gate is operational executable readiness, NOT continuous owner transfer.
Remaining implementation: durable transaction-bound continuation, uninterrupted
lease/private ownership transfer into the new shell, installed-shell/backend
readiness before old-shell exit, remounted frontend/native version refresh and
crash/partial-transfer acceptance. Do not equate a successful probe (which exits)
with a surviving replacement UI. Both enablement guards remain false; real signed
payload, registered native IPC and independent installed acceptance remain required.
