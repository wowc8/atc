# 049 — Native installed-bundle acceptance before replacement startup

The pinned updater's `Update::install` authenticates retained bytes but successful
return alone previously allowed a paused backend restart without validating the
resulting installed bundle/version. Add a bounded production-invoked gate, not an
enablement flag or a pretend shell relaunch.

- Native preparation supplies an explicit current executable to the plugin builder
  and retains its canonical extracted installation root with Update/bytes.
- Before intent/fence/drain, require that root to equal the trusted adapter's
  complete-bundle checkpoint source. No IPC path grants mutation authority.
- Inside Lifecycle Applying, after unchanged plugin re-verification/install, run
  fixed-path codesign deep/strict validation and plutil string extraction. Require
  exact candidate version before any replacement backend starts.
- Bound each read-only utility with exact-child/group observation and timeout
  cleanup; do not spawn detached shell commands or access signing material.
- Acceptance failure returns from the operation into existing stop-candidate,
  complete-checkpoint rollback and fresh paused rollback generation/readiness.
- Keep both native availability and signed-fixture acceptance false. This gate is
  wired into the real commit path but cannot run end-to-end until those independent
  acceptance requirements are satisfied. No test bypass switches are introduced.

The new Mac fixture signs only a disposable copy of /usr/bin/true with ad-hoc `-`:
no private keys, app launch, backend, real data or agents. It proves actual native
codesign/plutil success and exact-version behavior plus checkpoint-target binding.
The lifecycle regression separately verifies failure ordering with a fake adapter.
Neither proves a downloaded updater signature, notarization or real installer IPC.
Shell replacement, cross-shell lease/owner handoff, version/webview refresh and
crash/partial-failure installed acceptance remain explicit follow-up engineering.
