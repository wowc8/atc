# Destination activation 0452 — bounded partial checkpoint

Recovered on branch `sol/destination-activation-0452`, base `47198726ab1762107a8b4b4bf20a4c14f7043069`. Not full restore delivery, installed-product acceptance, or release authorization.

Retained implementation adds destination child/group/channel transfer into the existing desktop ledger, durable selected-home routing and native startup resolver, separate private destination activation, and guarded completion/history cleanup. Ordinary Settings integration and lost-custody recovery remain disabled/unimplemented; the composed native method is not an enabled Settings flow. Full-suite, bundled desktop and installed-product checks were not run in this bounded recovery.

Recovery fixed one test-only defect: `atc.server_main` defines dispatch under `__main__`, not an importable `main`; the fixture now executes that actual dispatch using `runpy.run_module`.

## Executed evidence

Use worktree source `PYTHONPATH`, `PATH=/private/tmp/atc-sol-package-venv/bin:$PATH`, `ATC_TEST_PYTHON=/private/tmp/atc-sol-package-venv/bin/python`, `CARGO_TARGET_DIR=/private/tmp/atc-activation-0452-target`.

- `cargo test --manifest-path tests/native-maintenance/Cargo.toml retained_destination_activation_transfers_routes_completes_and_quits -- --nocapture`: **1 passed**, 99 filtered, 9.56 s. One real Python/private-channel test exercises success plus six injected transfer/commit/activation/cleanup boundaries, wrong operation/transaction, exact ledger ownership, restart routing, and quit. Not installed product evidence.
- `cargo test --manifest-path tests/native-maintenance/Cargo.toml restored_candidate:: -- --nocapture`: **10 passed**, 90 filtered.
- `git diff --check`: passed.
- Native harness compilation succeeded; warnings remain for unused test import `Lifecycle` and existing dead-code `open_review`/`replace`.

Historical/recovery failed runs are preserved, not presented as passes: default `/usr/bin/python3` lacked FastAPI; supported interpreter then exposed `generation_worker_failed` caused by the bad fixture dispatch. Final fixed-dispatch run passed.

Logs and external handoff: `/Users/mcole_studio/AI_Stack/agents/stack_overflow/evidence/feedback-activation-0452-recovery-native-fixed.log`, `feedback-activation-0452-recovery-regression.log`, and `feedback-destination-activation-0452-recovery.md`.

Exact abandoned fixture PID20269 was verified against this worktree/cwd/stderr then terminated. Recovery failed-run fixture PIDs20779/20800 were likewise verified and terminated. Unrelated worktree children were left untouched. No merge, publication, release, production restart, or edits to other worktrees.
