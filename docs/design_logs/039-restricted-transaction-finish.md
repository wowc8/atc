# 039 — Restricted transaction finish and stopped-candidate rollback

Depends on PR381 (`fa79ef85d720541fcce3d68be9a5b7d07fef067a`).

The native single-file transaction now preserves a byte-for-byte closed database
copy after the managed backend releases its resources and transfers the canonical
lease. The existing online DB snapshot is retained separately. Payload/config
checkpoint coverage remains explicitly single-file: bundles fail closed.

Rollback requires retained lease and confirmed candidate stop (or no spawn),
restores payload/config/database through synced same-directory temporary files and
atomic renames, retires only the exact stopped candidate's review marker, then
starts current+2 rather than reusing candidate generation. Foreign/corrupt review
markers are retained and refuse restart. No provider/runtime auto-resume exists.

Finish means **restricted review ownership retained in this NativeAdapter**, not
normal-runtime handoff. It rechecks the owned child and canonical lease, records
finished_restricted_review_owned, and keeps intent/review markers, child handle,
private socket and lease. Dropping the controller is not an ownership transfer.

Persistent transaction-state phases: checkpointed_before_mutation,
candidate_starting, candidate_ready, candidate_stopped, rollback_restoring,
rollback_restored, finished_restricted_review_owned. State replacement is synced;
leftover pending state refuses further progress. The original intent is never
removed, even on success: native/Python ordinary startup continues to refuse all
interrupted/ambiguous phases. There is deliberately no automatic crash replay or
adoption of partial restore writes. Manual crash reconciliation remains missing.

Actual disposable Lifecycle.execute tests exercise production adapters and the
real restricted review lifespan, successful finish with a surviving child,
first-generation false-readiness followed by verified stop, exact byte restore,
rollback generation9 readiness, retained ownership and no finish after stop.
HTTP serving, full application/Tauri packaging, selected bundle trust, user/UI
invocation and durable transfer to another supervisor remain separate gates.
