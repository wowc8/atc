# 033 — Restored candidate abort retains cross-home custody

The source transaction now delegates candidate stop to its retained destination
NativeAdapter, which uses the existing exact OwnedChild and normal replacement
group-exit proof. Stale generations cannot signal. Failures retain the destination,
channel and both leases. Same-home destructive rollback rejects cross-home custody.

Explicit `abort_restored_candidate` validates source checkpoint, transaction and
source ledger exit; durably records stop-pending before cleanup and source-preserved
afterward. It writes no source payload/config/database and never restarts agents.
All startup blockers and rollback artifacts remain. Interrupted progress is not
authority to replay; lost in-memory child custody requires manual reconciliation.
This is in-process abort to a stopped source, not completed rollback/restart,
activation, desktop handoff or ordinary Settings availability.

Production-module integration tests spawn real shell process groups, assert stale
refusal, whole-group absence, retry after uncertain group/progress I/O, retained
leases, marker preservation and unchanged source bytes. These are not power-loss,
frozen-native or complete source-stop-to-destination-readiness acceptance.
