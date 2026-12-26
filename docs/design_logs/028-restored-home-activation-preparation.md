# 028 — Restored-home activation preparation (DRAFT, not activation)

The normal Settings recovery router now exposes `/activation/plan` and
`/activation/prepare`. These are backend integration surfaces, not enabled Settings
controls. The caller supplies the existing operation UUID; the server derives the
existing dedicated destination, never an arbitrary target or live overwrite.

Planning and preparation acquire the existing canonical destination `HomeLease`.
They verify the staging receipt against immutable source, mapped database, mapping
audit and review identity; consent binds those hashes, archive/mapping approval,
destination, exact staged identity, agents-paused and no-auto-resume policy.
Preparation revalidates consent and exclusively publishes a fsynced pending record
using the existing staging publication primitive. No DB/config/runtime is changed.
No marker is removed or adopted. Consent is content binding, NOT authentication;
this retains the existing trusted same-user local-filesystem API boundary.

Any pending entry (including truncated data, directory or dangling symlink) blocks
Python startup/review. Native ReviewSession also checks it before and after taking
the canonical destination lease. That post-lock check closes the check/flock race
with preparation. Python now accepts only explicit lstat FileNotFoundError as
absence for pending/staging guards; other lookup errors refuse startup as uncertain.
The source process and lease are not transferred by this slice.

## Not merge-ready / exact continuation gates

1. Add ordinary Settings review/confirmation/cancel UI, showing intended roots and
   detach decisions. Do not describe preparation as successful activation.
2. Native transaction must validate the exact pending document under continuous
   source AND destination ownership, fence/drain source admission, preserve full
   checkpoints and take authoritative process/DB-user closure evidence.
3. Materialize a separate normal-generation copy with recovered sessions/tasks
   explicitly stopped/interrupted and all automatic provider startup, reconnect,
   dispatch/replay and background scheduling disabled persistently. Original
   staged/review bytes remain rollback material; never merely remove the marker.
4. Start normal candidate through existing owned-child/private transport contracts,
   attest transaction + instance + exact generation readiness, atomically transfer
   desktop routing/ledger and only then commit the selected home durably.
5. Implement persistent recovery/status and explicit abort/rollback with retained
   artifacts and verified child exit; an interrupted preparation currently stays
   blocked intentionally. No marker-deletion recovery instructions are provided.
6. Prove failed publication/start/commit/restart and rollback at each boundary;
   prove normal Quit/second restart/Quit closes all owned descendants/listeners
   and releases both leases without resuming any recovered agent.
7. Reconcile independently owned PR378 before integrated review. Complete exact-head
   independent review, combined CI and ordinary packaged/native acceptance.

Do not enable a UI button or merge this draft as usable restore until these gates
are implemented. No distribution/updater acceptance or release policy is changed.
