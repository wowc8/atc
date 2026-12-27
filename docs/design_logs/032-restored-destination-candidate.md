# 032 — Restored destination custody and normal paused candidate

An internal `stage_restored_candidate` now composes the PR399 checkpoint owner with
`prepare_restored_candidate`. It validates retained source custody and checkpoint,
exact source transaction receipt, canonical destination and unchanged generation
receipt, then reacquires the existing destination lock without creating/replacing
it. The source owner retains a nested adapter and its exact child/group/channel.
It uses the established normal replacement launcher and private readiness protocol,
then compares BOTH restored instance and runtime generation plus native generation.

The selected sidecar's private restored dispatch validates inherited lock inode,
DB digest, policy/blocker/reservation equality and absence of extra recovery intent
before settings. A scoped ContextVar (not an environment flag) permits that exact
normal factory through the staging blocker; ordinary startup and restart still
refuse. The same inherited HomeLease and authoritative fenced admission are used.
Activation remains prohibited by the existing signed-update-only commit guard.
No markers are removed, no home selected and no desktop ledger transferred.

PR400 correction: only the validated private restored factory binds a historical
inventory evidence capability to its already-installed gate. It checks the offline
copy's detached terminal fields and paused controls before retaining exact session
identities. Fresh request-bound evidence requires destination lease custody, exact
restored UUIDs, replacement-pending and the admission fence with zero inflight work.
The normal Admission drain still checks active statuses, full bounded inventory,
identity equality and evidence expiry; ordinary live-source provider quiescence is
unchanged. No absent pane or disconnected label alone grants live-source idleness.
The capability is not activation permission; signed-update commit guards remain.
The new factory/channel and negative regressions are selected by both workflows.
Local Python execution was approval-blocked in the correction run; these changes
remain unaccepted until authorized behavioral and independent regression execution.

Unresolved destination custody is retained even if the source adapter is dropped;
this deliberately leaks process-local ownership until explicit recovery, not a
cleanup success. Stop/rollback/crash reconciliation and durable candidate-start
receipts remain unfinished. This is internal executable source, not a registered
Settings control, accepted actual restore, or approved production activation.

Acceptance still needs real isolated source-stop→destination candidate startup,
private readiness faults, exact process-group cleanup and rollback, frozen sidecar
imports, full desktop compile and independent review. Focused tests do not prove
those end-to-end properties. Dependency stack PR396–399 and separately PR378 remain
unmerged; no workflow reconciliation is required for this strictly stacked slice.
