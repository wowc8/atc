# PR391 early-Quit admission fix

PR: https://github.com/wowc8/atc/pull/391 (still draft/open; no merge).
Original reviewed head: `ac5b3e51e47c0b82dd0cf0c851a11d37fa734842`.
Immutable tested source: `146bffd2e5a2694655dfee4321eba75bc8123d07`.
Publication head is a subsequent evidence-only commit; source files unchanged after testing.

## Finding and correction

Read the independent report at `../evidence/feedback391-fixed-postmerge.md` and its original `review391-fixed/probe/early.rs` and `early-quit-original.rs`. Confirmed that normal Quit reserved its marker before the spawned backend passed HomeLease admission. The marker caused the backend to reject startup, then Quit timed out and future Quit saw recovery-required.

Normal Quit now checks for preexisting recovery intent, then awaits read-only identity on the existing private owned channel before reserving its own intent. The backend only starts that channel after HomeLease admission. Fence, drain, checkpoint, shutdown, natural successful exact-child exit/group absence, canonical descriptor transfer and generation-specific intent completion all remain after reservation and unchanged. No backend admission bypass, marker adoption/deletion on uncertainty, lease reopening or competing child reaper was added.

For startup exceeding the existing two-second transport bound, a timeout before accepting any peer retains the same native-created listener for retry. No frame was sent, so no late reply can be confused with another request. Every error after stream acceptance remains permanently fail-closed; no reconnect or replacement endpoint adoption is allowed. A pending-startup Quit leaves no marker and leaves runtime observation expected.

## Regression and receipts

`src-tauri/src/normal_quit_tests.rs` adds the independent probe's same 300ms pre-import wrapper around the unchanged real managed-transfer fixture, calling Quit without the old explicit startup fence. Original code fails with `maintenance_transport_timeout` (exit 101), preserved in `earlyquit/regression-before.log`. The added pending-startup case times out with no peer before spawning the same delayed fixture, verifies no marker, then successfully retries on the retained listener. Tests verify DB/resource close, checkpoint, natural successful exit, marker removal and real competing flock exclusion after reap, released only on adapter drop. The runtime-death regression additionally verifies Quit refuses and preserves the existing marker byte-for-byte.

All final commands use:

```sh
export PATH="/Users/mcole_studio/AI_Stack/agents/skunkworks/workspace/atc/.venv/bin:$PATH"
export PYTHONPATH="$PWD/src"
```

At the immutable source above:

- `cargo test --offline --locked --manifest-path tests/native-maintenance/Cargo.toml -- --test-threads=1`: **66 passed**, zero failures, exit 0 (`earlyquit/native.log`).
- `TAURI_CONFIG='{"bundle":{"externalBin":[]},"build":{"frontendDist":"../frontend"}}' cargo test --offline --locked --manifest-path src-tauri/Cargo.toml --lib -- --test-threads=1`: **74 passed**, zero failures, exit 0 (`earlyquit/desktop.log`). Compile-only exclusions, not a packaged app acceptance.
- Five repetitions of `cargo test --offline --locked --manifest-path tests/native-maintenance/Cargo.toml normal_quit -- --test-threads=1`: **4 passed each**, zero failures, exits 0 (`earlyquit/repeat-{1..5}.log`).
- `python3 -m unittest discover -s tests/packaging`: **16 passed**, exit 0 (`earlyquit/packaging.log`).
- `python3 -m pytest -q tests/unit/test_operational_ownership.py tests/unit/test_operational_transfer.py tests/unit/test_paused_candidate.py`: **12 passed**, one warning, exit 0 (`earlyquit/python-ownership.log`).
- `git diff --check`: clean.

The first focused pass predates added flock/recovery-marker assertions; full suites and all five repeated runs include those assertions. Existing dead-code warnings remain. Generated native target is local/untracked and not published. No other follow-up worktree was modified.

## Boundaries

This author correction does not replace independent re-review. Hosted checks for the new publication head must be evaluated separately. No merge, retarget, ready, live production, key, release, signing/feed operation or installation enablement occurred. `SIGNED_FIXTURE_ACCEPTED=false`. Normal replacement restart/generation handoff, nonempty provider/tmux finalization, recovery reconciliation and installed-app acceptance remain open. The independent external probe files were not edited or relabeled as passing; its exact delayed startup scenario is now a checked-in production-module regression.
