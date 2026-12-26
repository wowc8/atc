# PR393 repeat-update / fail-closed cleanup correction

Base: `326dffeed3b7ef0668a9fc62c88feaa1c2c44685`, existing `sol/normal-runtime-handoff` branch. Bounded source/test correction on 2026-12-26. PR remains draft/unapproved; this report does not supersede independent review authority or authorize merge/enablement.

## Corrections

1. **Cleanup errors retain a durable startup blocker.** Open the parent before unlink, hard-link the validated intent to `maintenance-intent.cleanup-pending`, sync the parent, unlink intent, then sync the parent. Only then remove the guard as the **last** operation. Every reported error leaves intent or guard; no fallible operation follows guard unlink. Both native `ensure_clear`/reservation and Python ordinary `HomeLease` startup reject any guard entry, including malformed/directory/dangling-link entries. A crash can resurrect the unsynced final guard unlink and conservatively require recovery; there is deliberately no promise of crash-durable clearance. Quit shares this safe cleanup primitive.
2. **Completed checkpoints are retained, not deleted or overwritten.** After generation transfer, durable commit and activation acknowledgement, create exclusive private `native-history-OLD-NEXT`, retain the transaction intent and commit-state receipt, move the entire completed checkpoint into it, and sync history and parent before clearing intent. A collision/partial history fails closed with ownership and intent retained. The next transaction can create its own fresh fixed-path checkpoint. Failed/incomplete transactions are never rotated/adopted automatically.
3. **Transaction-local state resets only after successful new intent reservation.** Reset rollback, stopped-candidate, readiness, checkpoint-record and database state. Reject begin while a candidate/replacement remains owned; failed begin does not reset recovery state. Runtime ledger, exact child, channel, identity, lease and generation ownership are preserved.

## Original independent probes retained

`src-tauri/src/repeat_update_tests.rs` incorporates the original `evidence/independent393/original-probes-final.rs` probes, preserving real server/SQLite setup, actual permission faults, stale generation 777 rejection, exact-child/ledger checks, direct canonical flock contenders and continuous external flock monitoring. Existing production integration tests were not replaced.

- Original mode 0500 actual unlink denial: passes, intent and activated generation 2 retained.
- Original mode 0300 directory-open fault: same actual filesystem scenario; fixed result is `update_intent_uncertain`, original intent retained, and `ensure_clear` refuses. It now fails before unlink rather than returning with absent intent.
- Original repeated update after success: 1→2, then **3**, successful and ledger-owned.
- Original repeated update after rollback: failed candidate 2→rollback 3, then **candidate 4**, successful and ledger-owned. No diagnostic checkpoint rename/workaround is used. Assertions additionally require retained completion evidence for BOTH transactions and exact expected second generation/ledger ownership.
- New post-unlink **injected sync-error** test: intent absent, durable guard bytes preserved, startup and fresh reservation refused. This is explicitly distinct from the actual filesystem permission test, not physical power-loss evidence.
- Python guard-only startup: file/directory/dangling symlink all refused; rejected attempt releases its own flock.

The retained probe log's `ledger_owned=false` prints the old selected generation after successful transfer; added assertions verify the new generation is owned. Continuous native-run exclusion samples: 248, 255, 279, 728; no sampled acquisition occurred. This is sampled evidence, not proof about every instant.

## Verification

Supported Python PATH prefix: `/Users/mcole_studio/AI_Stack/agents/skunkworks/workspace/atc/.venv/bin`; `PYTHONPATH=$PWD/src`. All Cargo commands offline and locked, serialized tests.

- Fresh isolated native target: `cargo test --offline --locked --manifest-path tests/native-maintenance/Cargo.toml -- --test-threads=1 --nocapture`: **71 passed**, exit 0 (`evidence/repeat393/native-fresh.log`).
- Desktop library: `TAURI_CONFIG='{"bundle":{"externalBin":[]},"build":{"frontendDist":"../frontend"}}' cargo test --offline --locked --manifest-path src-tauri/Cargo.toml --lib -- --test-threads=1`: **79 passed**, exit 0 (`desktop.log`). Packaging exclusions are compile/test only; no installed application launch.
- Same five Python suites as independent review: home ownership, maintenance checkpoint/integration, desktop packaging, packaged runtime: **37 passed, 2 skipped**, exit 0 (`python.log`). Skips require actual PyInstaller sidecar. Existing Starlette deprecation warning remains.
- Ruff changed Python source/test: pass (`ruff.log`). `git diff --check`: pass.

**Cache pitfall:** first shared-target native invocation executed the archived independent diagnostic binary (69 tests), not the live revised test inventory. Its failure log is preserved as `native.log` but is NOT fixed-source acceptance. A completely fresh `evidence/repeat393/native-target` compiled actual current modules and ran all 71 tests including the new regression names. Desktop separately compiled actual current modules and executed 79 tests. Native/desktop counts overlap and must not be summed as distinct scenarios.

## Boundaries / cleanup

No production launch, signing-key/feed change, release, merge, retarget or enablement. Disposable tests include the pre-existing ad-hoc signed fixture tests, not release signing. No packaged GUI callback or physical crash/power-loss acceptance is claimed. Source remains disabled by existing gates and needs independent re-review. Original independent archive, scripts and logs remain unchanged; no unsafe evidence deletion. Scoped final process inspection found no matching probe/test backend processes. Completed test jobs and disposable test homes cleaned up by their fixtures; build/log evidence intentionally retained.
