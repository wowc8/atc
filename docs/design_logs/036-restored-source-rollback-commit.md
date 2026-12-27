# 036 — Explicit source rollback ownership commit

`commit_restored_source_rollback(operation, transaction, generation)` continues the
existing NativeAdapter only after its explicit paused source restart. It requires
the exact reserved old+2 generation, checkpoint integrity and operation/transaction,
retained stopped destination custody and both leases, and paused-source phase.
It does not reconstruct custody from progress files or activate the destination.

The shared normal replacement handoff rechecks private paused readiness and old
ledger/group exit, transfers the exact child/group/channel/identity into the same
desktop ledger, then exclusively writes and syncs a source rollback commit receipt
and durable generation-bound handoff phase. The private peer admits unfencing only
for the exact fresh runtime identity, source/rollback generations and matching
checkpoint operation, transaction and destination. Agents remain paused: no resume
callback, provider spawn or retained-session reconnect is added.

Only after acknowledged private activation does the owner preserve checkpoint and
intent/state history and use the existing guarded durable intent cleanup protocol.
Destination lease, checkpoint receipt, transaction binding and destination blockers
are retained. This is not a marker-deletion shortcut. Failures after transfer keep
the fresh generation in the authoritative ledger and intent blocked; no automatic
rollback, replay or generation reuse is allowed. A lost acknowledgement is an
explicit recovery requirement, not permission to restart another backend.

The existing Python-backed normal runtime integration includes source rollback
success and after-transfer/commit/activation and progress-I/O fault boundaries;
private-channel Python cases cover wrong phase, identity, transaction, generation,
resume flag, missing receipt and boolean intent. A pure Rust guard probe verifies
fresh-generation/history prerequisites for durable cleanup. These are isolated
fixtures, not installed desktop or physical power-loss acceptance.

Remaining: lost-custody recovery, destination activation, selected-home routing and
ordinary Settings invocation; independent combined acceptance remains required.
