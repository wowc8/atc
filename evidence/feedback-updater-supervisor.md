# Updater supervisor follow-up — DRAFT / NOT delivery acceptance

## Identity and scope
Source commit: `a3e927ab076a4b26a5c94f2fc6f5551584585980`.
Base: PR390 fixed `a3d9494aad948f5bb08ca270488192b580e180aa`; fresh GitHub readback found PR390 OPEN, not merged.
Separate worktree: `/Users/mcole_studio/AI_Stack/agents/stack_overflow/atc-updater-supervisor-followup`, branch `sol/updater-supervisor-followup`.
Inspected globalfeedback390-fixed-postmerge.md, feedback390-fix.md and feedback-supervisor-review-1855.md before implementation. Reused the prior unpublished continuation by copying its diff and owned_child.rs; the original worktree, retained native fixture and its processes were not changed or signaled.

## Implemented
- Desktop and NativeAdapter share one exact Child owner through the existing generation ledger. No parallel background reaper. Backend spawn has a dedicated process group.
- Shutdown acknowledgement transfers and validates the canonical root/DB lease; adapter now requires exact-child **natural successful exit and group absence**, then validates the still-retained lease. Forced cleanup is not lifecycle success.
- Natural observation permanently revokes numeric signal authority after reap; timeout retains ownership. Darwin missing getpgid identity never authorizes a signal; only observation/reap follows.
- Moved fallible log cloning before spawn and adapter binding after desktop-ledger attachment. This closes those two post-spawn fallible setup windows; attach rejection cleanup remains a separate unresolved uncertainty path.
- SignedUpdate finish explicitly refuses `normal_update_restart_not_bound` unless recovering an already rolled-back generation. Restricted restore-review finish can no longer masquerade as successful normal update restart. This is a fail-closed distinction, NOT implementation of normal replacement startup.
- New real disposable child tests cover natural success, nonzero status preservation, timeout/recovery, bounded/idempotent force and already-exited leader. Transaction tests again assert natural successful backend exit. Existing real adapter rollback tests cover exact payload/config/DB restoration, candidate stop, retained lease and durable intent/review markers.
- `SIGNED_FIXTURE_ACCEPTED=false` and installation UI/native gates remain unchanged.

## Verification
Commands use supported Python PATH `/Users/mcole_studio/AI_Stack/agents/skunkworks/workspace/atc/.venv/bin` and offline locked Cargo; fixtures only in disposable temporary homes.
- `cargo fmt --manifest-path src-tauri/Cargo.toml` and `git diff --check`: pass.
- Initial full native run: 58 passed / 2 failed. Already-exited child exposed Darwin getpgid behavior, corrected in source. Review-activation test returned candidate_readiness_failed; retained as an unresolved acceptance failure, not hidden.
- Actual desktop library compiled successfully with compile-only `TAURI_CONFIG={"bundle":{"externalBin":[]},"build":{"frontendDist":"../frontend"}}`; its test run and subsequent native runs are recorded in logs. This does not launch a packaged app.
- Exact source-head focused test results and final run receipts appended below.

## Remaining blockers / do not enable or merge as completed lifecycle
1. Normal selected shell/sidecar replacement and normal-runtime readiness/handoff are NOT implemented. Signed updates deliberately refuse normal completion. Retained candidate remains a restricted paused review worker owned by NativeAdapter, not a transferred replacement desktop ledger child.
2. Normal Quit still uses forced group teardown and discards errors; awaited provider/tmux/resource finalizers and exit refusal/retained cleanup ownership need a dedicated normal shutdown state machine. Do not claim packaged Quit acceptance.
3. Runtime death/error reporting removed in the inherited continuation needs a generation-bound non-reaping observer. Pipe-copy errors remain unreported. Attach rejection uncertainty needs retained cleanup ownership and injected tests.
4. Whole-product real signed installed-app fixture, interrupted/partial installer, unsupported architecture/trust, rollback failure and crash reconciliation, webview/version refresh and normal resource closure remain unaccepted. Synthetic ad-hoc bundle tests are not signed distribution acceptance.
5. Source review, exact-head full desktop/native suites and CI must pass before any later source approval. No feed, release, key access/rotation, production-home operations, agent resume or main merge performed.

## Final exact-source verification and publication

Draft PR: https://github.com/wowc8/atc/pull/391 (base `sol/updater-activation`, not main).
Tested immutable Rust source head: `a3e927ab076a4b26a5c94f2fc6f5551584585980`; subsequent commit adds only documentation and receipts.
- Exact-head owned_child filter: **5 passed / 0 failed**.
- Exact-head transaction_finish_tests filter: **3 passed / 0 failed**, including real candidate rollback and corruption refusal; restored natural-success assertions included.
- Exact-head full native harness: **61 passed / 0 failed**, 0 doctests, 50.25s.
- Exact-head actual desktop library: **69 passed / 0 failed**, 51.45s. Full lib.rs wiring compiled. Compile-only configuration excludes packaged build outputs; no installed app launch.
- Correct full-run environment requires BOTH supported Python PATH and `PYTHONPATH="$PWD/src"`. Initial inherited PYTHONPATH caused review-worker readiness failure. Correcting only the documented checkout environment made the full test pass; no test assertions were removed. Expected competing-lock probe prints BlockingIOError while the test passes.
- Initial native receipt 58/2 and desktop receipt 67/2 retained; intermediate corrected-child native 60/1 retained. They predate the complete source/environment corrections and are not reported as exact-head passes.

Reproduce from this worktree:
```
PATH="/Users/mcole_studio/AI_Stack/agents/skunkworks/workspace/atc/.venv/bin:$PATH" PYTHONPATH="$PWD/src" cargo test --offline --locked --manifest-path tests/native-maintenance/Cargo.toml -- --test-threads=1
TAURI_CONFIG='{"bundle":{"externalBin":[]},"build":{"frontendDist":"../frontend"}}' PATH="/Users/mcole_studio/AI_Stack/agents/skunkworks/workspace/atc/.venv/bin:$PATH" PYTHONPATH="$PWD/src" cargo test --offline --locked --manifest-path src-tauri/Cargo.toml --lib -- --test-threads=1
```
Receipts are committed under `evidence/updater-supervisor/`. Hosted CI and independent exact-head review are not claimed complete.

This bounded follow-up is partial safety progress, not fulfillment of the complete requested shutdown/restart delivery.
