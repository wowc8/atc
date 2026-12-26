# Native signed fixture — completed disposable install and rollback

Branch: `sol/signed-fixture-acceptance`, PR #394.
Base: `4bcc2e874a085e78a1886a46dbfa77def47abfdf` (merged #393).
Verdict: **PASS for this compiled disposable native fixture; HOLD for production acceptance.**

## Completed and observed

Inspected the outstanding process state and `evidence/native-signed-fixture-test.log` first: no fixture process remained and the prior run had passed both positive paths. Did not blindly repeat it. Strengthened assertions, then ran the exact final Rust source and read back its completed log: **exit 0, 1 passed, 0 failed, 5.60 seconds**, plus successful doc-tests. `cargo fmt --check` and `git diff --check` passed.

`tests/native-signed` is a separate, non-publishable, locked Cargo test crate. Its fixture is compiled only under `cfg(all(test, target_os = "macos"))` and ignored unless explicitly selected. It imports the actual production Lifecycle/NativeAdapter modules through `tests/native-maintenance`, uses Tauri 2.13.1 MockRuntime and pinned updater 2.14.1, and copies the production updater plugin configuration (including signed-version requirements). It does not invent a second lifecycle implementation.

For each path it builds a fresh disposable Mach-O app, ad-hoc codesigns it, creates a changed candidate app, ad-hoc codesigns that, archives it, and signs the archive for version 9.0.0 with the **existing authorized Tauri signing key only**. Custody ownership, no-symlink and 0700/0600 permissions are asserted. Public key must match production configuration. Private material stays outside Git; password is passed only in signer environment; signer output is suppressed. No signer/key generation, rotation or provisioning occurred.

### Native verification negatives

- Actual `Update::verify` and `Update::install` reject an invalid signature.
- Actual updater native download rejects a TCP response advertising full Content-Length but closing after half the body.
- Every installed bundle file remains byte-identical and no maintenance journal exists after these negatives.

### Successful native install and health

- The same selected actual `Update` object downloads, explicitly verifies and installs the authorized signed archive. No second metadata lookup or reconstructed Update intervenes.
- `Update::install` executes inside `Lifecycle::execute(..., Purpose::SignedUpdate, ...)`, after the actual adapter fence/drain, stopped child/database, retained canonical lease and checkpoint steps.
- Managed child and process group are attached to the real `OwnedBackend` ledger. The original child is additionally checked for clean natural exit inside the install closure.
- Every installed bundle file equals the signed candidate's file snapshot, not just its resource marker.
- Real normal Python backend activation/private readiness succeeds as exact generation 2; adapter and desktop ledger agree on that owner.
- `/usr/bin/codesign --verify --deep --strict` passes on the installed app.

### Candidate activation failure and rollback

- Native signed installation succeeds first and candidate bundle bytes are checked.
- The selected normal command exits with status 23 specifically for candidate generation 2; rollback generation 3 runs the real normal backend.
- Lifecycle returns its rolled-back error, actual NativeAdapter restores **every original bundle file byte-for-byte**, and exact generation 3 owns the ledger and passes readiness.
- Strict deep codesign passes on the restored app.
- This is **post-install candidate-start failure**, not a simulated or demonstrated partially failed platform installer.

### Natural Quit and custody cleanup (both paths)

- `NativeAdapter::graceful_quit()` succeeds. Its actual implementation requires graceful private-channel shutdown, transferred lease and clean `wait_natural`, not a forced signal.
- Quit journal is absent afterwards and retained lease validation succeeds.
- An independent process cannot acquire the canonical home lock while the adapter retains it (exit 23), but can immediately after adapter drop (exit 0).
- The disposable canonical lock file is removed after release, the temporary fixture directory is closed, and its absence is asserted.

## Reproduction

Use an absolute Python interpreter with this project's backend dependencies installed. The final observed run used:

```sh
ATC_FIXTURE_PYTHON=/Users/mcole_studio/AI_Stack/agents/stack_overflow/evidence/signed-updater/test-venv/bin/python \
ATC_SIGNED_FIXTURE_CUSTODY="$HOME/.local/share/atc-updater-signing" \
cargo test --locked --manifest-path tests/native-signed/Cargo.toml \
  --target-dir /Users/mcole_studio/AI_Stack/agents/stack_overflow/atc-updater-activation/src-tauri/target \
  -- --ignored --nocapture --test-threads=1
cargo fmt --manifest-path tests/native-signed/Cargo.toml -- --check
```

The explicit target directory reused the previous completed run's cache; no other Cargo/fixture process was running at inspection. For independent runs, prefer a private explicit `--target-dir tests/native-signed/target` (initial compilation may take longer). Never rely on ambient `CARGO_TARGET_DIR`. Check the exact selected interpreter's required imports before execution. The earlier ambient-interpreter mismatch is fixed by requiring `ATC_FIXTURE_PYTHON` for all Python subprocesses. The final compile reports only two existing dead-code warnings in imported maintenance modules.

## Preserved boundaries / remaining acceptance

`git diff --exit-code 4bcc2e8 -- src-tauri/src/signed_update.rs src-tauri/tauri.conf.json` passed. Production `SIGNED_FIXTURE_ACCEPTED` remains **false** and `.https_only(true)` is unchanged. All native fixture path/transport selection is test-only. No production Rust/config change or actual bug fix was required.

Loopback HTTP transport here exercises the native library, not production HTTPS/feed discovery. MockRuntime is not registered IPC/webview confirmation or a full desktop shell. The synthetic ad-hoc app and real backend command are not a frozen packaged ATC.app sidecar, Developer ID/notarization, architecture/layout distribution acceptance or GUI Quit/idle-WebSocket acceptance. No claim is made for partial platform-installer failure, rollback faults, changed checkpoints, active/unknown work, concurrency or cancellation in this new fixture. Prior lower-layer signing/filegraph evidence remains in `evidence/feedback-signed-fixture.md` and must not be confused with these native paths.

The existing protected publication-environment/reviewer prerequisites remain separate from local fixture execution; no fresh environment configuration claim is made in this follow-up. Independent review and exact-head CI are still owed. **Do not enable production acceptance based on this report.** No production app, feed, release, merge, signing secrets, key custody or repository protections were changed. Publication here means fixture code/report on the existing draft PR only.
