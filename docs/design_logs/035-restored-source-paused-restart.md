# 035 — Explicit paused source restart after cross-home abort

The existing native restored transaction now exposes an internal explicit
`restart_restored_source_paused(operation, transaction)` continuation. It first
uses the existing bound abort path to verify checkpoint integrity, old source
ledger/group exit, transaction identity and exact destination cleanup. It retains
both leases and the destination adapter; it never restores files over the untouched
source or invokes same-home rollback.

Before spawn it validates the restore intent's old/candidate/rollback generations
and syncs `restore_source_restart_pending_N`. It consumes the reserved single
rollback attempt and uses the existing normal replacement supervisor at old+2,
then verifies private normal readiness and syncs `restore_source_ready_paused_N`.
The source's new runtime identity is fresh, admission remains fenced and agents
remain paused. Existing source/destination markers, receipts and checkpoint survive.
Repeated calls, including failed startup, require explicit recovery; no generation
is reused automatically. Candidate stop now distinguishes the retained destination
from the source rollback replacement and refuses stale generation cleanup.

Python inherited-replacement admission admits this restore purpose only for the
exact old+2 rollback generation with coherent candidate/old fields and matching
restart phase, in addition to existing canonical inherited/flock checks. Ordinary
startup, unrelated native-home blockers and cleanup-pending remain refused.
The private activation verb still refuses restore purpose: this is NOT activation.

Tests extend the existing production-module native normal replacement test with
real source shutdown, separate destination shell/lease cleanup and normal source
restart/readiness. Focused Python cases cover paused admission and stale generation,
phase, source and boolean-generation refusals. Local behavioral Python/native
integration execution requires normal test execution authorization; a denied run
is not acceptance. Source compilation alone is not behavioral acceptance.

The integration fixture must establish the initial source's authenticated,
generation-bound identity and fence response before reserving maintenance intent.
Ordinary HomeLease startup correctly refuses a preexisting intent; spawning the
child alone is not a readiness rendezvous. Initial child stderr is file-backed
and included in failure logs, with the failed disposable home retained. This
fixture ordering does not relax production startup admission or timeouts.

Unfinished: lost-custody crash reconciliation, source rollback desktop/ledger
commit and unfencing, destination durable activation, selected-home routing,
desktop ownership transfer and ordinary Settings invocation. No installed-product,
physical power-loss or complete rollback acceptance is claimed.
