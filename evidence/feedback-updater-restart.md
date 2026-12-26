# Updater restart continuation — DRAFT / INCOMPLETE DELIVERY

Draft PR: https://github.com/wowc8/atc/pull/392 (stacked on PR391 branch, not main).
Source head: `19dac9232586ac9494a4eb604b9f42c426f051a2`.
Base: `8e12b8143f754602330a7d74db6f173000f0afd9`.
Separate worktree: `/Users/mcole_studio/AI_Stack/agents/stack_overflow/atc-updater-restart`, branch `sol/updater-restart`.
Read global feedback-updater-supervisor.md, architecture, code structure, patterns and maintenance design before changes. Independent review retains PR391 ownership.

## Implemented operational paths
- Desktop ExitRequested now prevents immediate exit, runs a blocking graceful shutdown through the existing native-owned channel, awaits the backend lifespan/DB closure, receives and validates the canonical lease, proves natural successful exact-child/group exit, and only then approves exit. No SIGKILL fallback or dropping the owner on refusal.
- Normal Quit uses a distinct fsynced normal_quit intent. Success clears only that generation's quit intent; errors retain the durable blocker and ownership. Existing update/restore blockers cannot be removed by Quit.
- Generation-bound desktop observer uses waitid(WNOWAIT|WNOHANG), without reaping or relinquishing numeric signal authority. It serializes with maintenance and stops observing after fencing; expected shutdown is not reported as runtime death. Unexpected exit/observation failure sets the existing native error state and attempts a private fsynced runtime_death startup blocker. Persistence failures are included in the error rather than claimed successful.
- Real disposable process/SQLite test proves graceful Quit reaches resource closure, checkpoint retention, natural success and retained canonical lease. Additional tests cover non-reaping observation/status preservation and refusal to clear a runtime-death blocker as a quit intent.

## Explicit incomplete requested work / review blockers
This does NOT fulfill the requested complete normal updater restart lifecycle. Selected replacement normal backend/shell startup, full normal-runtime readiness, candidate transfer to desktop ledger, webview/version refresh and runtime-death automatic rollback are NOT implemented. The prior normal_update_restart_not_bound refusal remains. Existing durable update rollback is retained and regression tested, not newly extended to runtime-death recovery.

Quit is operational only for the existing authoritative EMPTY retained-runtime inventory contract. Provider/tmux finalization for retained sessions is not added. A refused Quit remains fenced with durable intent and requires explicit recovery; retry is not recovery. A live recovery review must be closed first. Error is exposed through existing native backend_startup_error state; new frontend push/poll presentation is not provided. Pipe-copy error reporting and rejected-attach uncertainty remain inherited gaps.

Restore stays paused. SIGNED_FIXTURE_ACCEPTED=false, installation UI and native source gates unchanged. No production process restart, home/DB operations, signing-key access, feed/release publication, main merge or session resume.

## Verification and exact receipts
Receipts: `evidence/updater-restart/`.
- Formatting and git diff --check passed.
- Corrected environment full native suite: 64 passed / 0 failed, 0 doctests (52.62s). Full desktop suite: 72 passed / 0 failed (51.95s). These runs preceded the final tiny expected-shutdown observation guard; do not label them immutable-final-source full passes.
- Immutable source-head desktop focused normal_quit: 2 passed / 0 failed. This compiles actual lib.rs including the observer and ExitRequested wiring; compile-only TAURI_CONFIG excludes unbuilt package artifacts. No packaged app was launched.
- Immutable source-head final full desktop: **72 passed / 0 failed (53.99s)**. Immutable source-head native owned_child filter: **7 passed / 0 failed (0.57s)**, including non-reaping observer. All tested Rust source is `19dac9232586ac9494a4eb604b9f42c426f051a2`; subsequent commit is evidence only.
- Initial background invocations omitted explicit supported PATH and selected Apple Python 3.9: native 55 passed / 9 failed, desktop 62 passed / 9 failed. Original failure logs retained. Corrected runs explicitly set BOTH PATH and PYTHONPATH; no assertion was removed.
- Native first probe used inherited shared target and was not trusted as a fresh build. All reported new-source verification uses the worktree-local native target; desktop target is a private APFS clone of the prior build cache, recompiled at the new path. Build outputs are not committed.

Reproduce:
```
PATH="/Users/mcole_studio/AI_Stack/agents/skunkworks/workspace/atc/.venv/bin:$PATH" PYTHONPATH="$PWD/src" cargo test --offline --locked --manifest-path tests/native-maintenance/Cargo.toml -- --test-threads=1
TAURI_CONFIG='{"bundle":{"externalBin":[]},"build":{"frontendDist":"../frontend"}}' PATH="/Users/mcole_studio/AI_Stack/agents/skunkworks/workspace/atc/.venv/bin:$PATH" PYTHONPATH="$PWD/src" cargo test --offline --locked --manifest-path src-tauri/Cargo.toml --lib -- --test-threads=1
```

No hosted CI/source-review acceptance claimed. Keep draft; do not enable or merge as complete lifecycle.
