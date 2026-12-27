# 031 — Restored activation source-custody continuation (incomplete)

The trusted `NativeAdapter::checkpoint_restored_activation` continuation now joins
PR398's private paused-generation materializer to the existing live-source
transaction. It validates native custody configuration, reserves RestoreActivation
intent, fences and drains authoritative admission, refuses active/unknown work,
requests the existing DB checkpoint and graceful owned shutdown, retains the same
canonical lease, proves desktop-ledger group exit, and saves/verifies the complete
payload/config/DB checkpoint. No independent source stopper or lease owner exists.

A create-new, file-and-directory-synced receipt binds operation, transaction,
source native generation and materialization receipt after checkpoint completion.
Failures retain intent, stopped-child/lease custody and checkpoint evidence. No
automatic rollback, marker deletion, candidate selection or agent startup occurs.
Partial receipt writes remain recovery-required, never replay authority.

This is a callable production adapter stage, NOT an exposed Settings command or
complete normal activation. It intentionally does not stop the user's source via
ordinary UI while downstream recovery is unfinished. Missing stages are destination
lease reacquisition and artifact revalidation, normal restored candidate startup,
exact private generation readiness, selected-home persistence and desktop routing/
ledger transfer, durable activation commit, and explicit candidate-stop/rollback/
crash recovery. The materializer releases its destination leases before this
continuation's source checkpoint; its receipt is historical evidence, not authority
to start a destination without reacquiring and revalidating it. A crash before the
final receipt can leave separate destination pending and source intent records;
manual inspection is required, not automatic recovery inference.

Tests exercise the production prefix ordering with injected backend failures at
every stage, active/unknown drain and uncertain group exit. These mocks are not
real source shutdown, restored candidate readiness, rollback or packaged acceptance.
No production enablement, signed-update gate or automatic-agent policy changes.
