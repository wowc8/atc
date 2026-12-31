# PR407 installed-shell continuation — bounded author checkpoint

Starting exact HEAD: 4acc0ba7db16e3789e4d5b8a87914e721756bea9 on sol/feedback-integrated-publication-0627. Read parent evidence/feedback407-shell-review-1141.md first (not present in author checkout). Review correctly identifies that executable probe exits before runtime and normal replacement retains backend ownership in old shell.

Scope: implement a bounded production continuation improvement with ordinary tests; preserve both enablement guards and signature checks. No runtime/data, recovery command retry/bypass, key access, merge/release, cron, parent ledger changes, or foreign process signals. Full desktop transfer is NOT delivered at this checkpoint. Publication and exact-head readback reserved within hard bound.

## Bounded production change (NOT feature delivery)

Added a native-only single-use Lifecycle continuation callback at the real confirmed updater call path after paused candidate readiness and before irreversible finish. It receives the retained owner and exact candidate generation. Adapter checks purpose, generation, readiness, replacement custody, canonical lease and update intent, then explicitly returns installed_shell_continuation_unavailable. This is a fail-closed reversible boundary, NOT actual installed Tauri invocation; no new probe was added. Existing enablement guards/signatures unchanged.

Functional testing found that existing forced ready-candidate stop leaves DB WAL/SHM, preventing safe rollback after a post-readiness error. Changed ready normal candidate cleanup to reuse canonical private fence/idle/graceful shutdown/lease-return and exact-child/group exit. No forced-kill fallback after graceful shutdown failure. Existing partial-start cleanup remains unchanged. Added native continuation refusal/rollback fixture plus three lifecycle callback tests (generation/order, no replay, cleanup failure, skipped continuation on install/readiness failure).

Initial 24 lifecycle tests passed. Initial native suite failed its new rollback assertion, exposing the WAL cleanup issue above; original failed log retained. Final corrected runs recorded in *-native-final.log and *-lifecycle-readback.log. Cargo config uses isolated HOME/ATC_HOME/tmp/tmux and existing packaged-test Python venv; source-native server fixtures use YAML ephemeral ports. No GUI/runtime acceptance claim.

A combined read-only diagnostic command was denied approval_required / tirith:pipe_to_interpreter and was not executed, retried, or rerouted. Original recovery denial remained untouched. Direct file reads showed ready backend startup and no rollback generation log in the failed fixture. Failed fixture files preserved for reviewer inspection.

## Exact remaining path

normal_replacement.rs::continue_installed_shell must launch and retain the accepted installed Tauri shell, transaction/checkpoint-bound private continuation and uninterrupted lease, new-shell-owned backend child/private channel, shell+backend/UI readiness; stop_candidate must retain all new custody before failure. lib.rs ordinary startup currently ensure_clear + fresh backend creation cannot be reused unchanged. finish_normal_bound currently transfers backend into OLD shell, not a new shell. Complete new shell final custody/activation and old shell awaited exit, crash/partial transfer/rollback and installed GUI acceptance before enablement. No merge/release/key access, parent ledgers, cron, real data/backend restart, or foreign signals.
