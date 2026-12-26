# Restored-home desktop acceptance — INCOMPLETE / FAIL CLOSED

## Scope and provenance
- Owner: Sol; parent Astra reviews. No merge, release, production home, agent restart, or private-key access.
- Isolated worktree: `/Users/mcole_studio/AI_Stack/agents/stack_overflow/atc-restore-desktop-sol`, branch `sol/restore-desktop-acceptance`.
- Actual base: `1609fd9bb4af39b63f2e59e0ee7f6baa7ae9ee75`. Supplied `3871609fd9...` is not a Git object; `387` appears concatenated with the real base. Parent checkouts untouched; only copied dependencies/build caches were used.
- Evidence directory: `/Users/mcole_studio/AI_Stack/agents/stack_overflow/evidence/restore-desktop`.

## Fresh build gates
- Initial dependency copy did not provide tsc. Worktree-local `npm ci --no-audit --no-fund` succeeded; `npm run build` passed (1081 modules). Existing semver types are present; no dependency fix warranted. See `npm-ci.log`, `frontend-build.log`.
- Standard `tauri build --debug --bundles app` FAILED its version-consistency check: Rust `tauri-plugin-updater=2.14.1`, NPM updater `2.10.0`. See `desktop-build.log`. This remains a standard-recipe blocker.
- Direct `cargo build` passed, then `tauri bundle --debug --bundles app` produced a **diagnostic experimental** app using actual sidecar, with ad-hoc signing (`signingIdentity: '-'`) and updater artifact generation disabled. No missing-artifact override, externalBin removal, fabricated frontend assets, or source-server replacement. This alternate build is NOT a pass of the standard build gate, signed-release acceptance, or enablement authorization.
- Diagnostic app: `atc-restore-desktop-sol/src-tauri/target/debug/bundle/macos/ATC.app`.
- Static deep/strict codesign verification passed. Bundled sidecar SHA-256 `ac290334f33580be28418077a9f49a86d5612b43eb1aa9eb617cde0dd13c7d9f`. Runtime acceptance is separate.

## Desktop and isolation
- Fresh screen capture visually inspected: Finder desktop visible, no lock/login screen. Active console plist has no lock flag. `desktop-preflight.png` proves desktop availability only, NOT ATC rendering or restore acceptance.
- Native frontend hardcodes `127.0.0.1:8420` in readiness, REST, WebSocket and terminal paths; no existing isolated-port configuration was found. 8420 was probed and free, but no app was launched against it. A broader routing change is needed for the requested isolated-port webview test.
- No archive/map/stage/confirm/open path was driven through real Tauri IPC/webview. No ATC screenshot acceptance, no native IPC acceptance claimed.

## Native-controller fallback (not IPC)
- Own-branch test correction fixes Cargo-manifest-relative repo root (`..`, not `../..`), adds optional `ATC_TEST_SIDECAR` to invoke the actual frozen executable, and checks close/reopen plus marker/database preservation.
- Bundled-sidecar controller test FAILED with `candidate_readiness_failed` before typed inventory. See `native-review.log` and `native-review-exit.txt`. Therefore packaged enablement remains blocked.
- Further diagnostics: actual **bundled** sidecar normal startup/shutdown and inherited-FD maintenance protocol tests **2/2 passed** (`frozen.log`). Ports 57987 and 58029; bootloader/worker exits verified by harness. Maintenance: unauthenticated 401, authenticated 200, mutation 403, runtime_enabled=false, marker retained, stop ACK, exit0. This is direct frozen-executable protocol acceptance, not Tauri IPC.
- Native ReviewSession controller test also FAILED against the raw pre-bundle sidecar (`native-review-raw.log`), with the same `candidate_readiness_failed`. Therefore ad-hoc bundle signing is not established as the cause.
- Source-Python variant of the same corrected controller test **passed**, including close/reopen and source/staged marker preservation (`native-review-source.log`). Source success is not packaged acceptance.
- Candidate startup readiness has a fixed 2-second deadline (`paused_candidate.rs`); the direct frozen test permits 30 seconds. A startup-budget mismatch is a diagnostic lead, **not a verified root cause**. No timeout/security behavior was changed to manufacture a pass.
- All managed processes completed. No desktop app launched, hence no native app/tmux teardown claim. Direct frozen tests record no surviving workers and verify both listeners closed. Failed native tests retain disposable diagnostic fixture homes under `/private/var/folders/.../T/activation-<test-process-pid>`; no matching live children were observed at final process inspection. Do not treat retained fixtures as production data.
- Build process handles: `proc_825e53515711` (standard build, failed), `proc_fb7252f7890c` (Cargo, passed), `proc_f2bc7a1b2886` (bundle, passed). Runtime handles: `proc_e50398d12b8e` (bundled controller, failed), `proc_cf653dc715dd` (frozen direct tests, passed), `proc_393a98d7340f` (raw controller, failed). Process list empty at readback.


## Enablement verdict
`RecoveryActivation.tsx` remains unchanged with `accepted=false`. No gate was unconditionally bypassed; no product behavior changed. Usable Settings activation is **not completed**. Remaining required gates: coherent standard Tauri dependency/build path, isolated native routing, successful real command invocation, typed inventory + source preservation + review/no-autoresume + close/reopen, meaningful inspected ATC screenshots, parent review.
