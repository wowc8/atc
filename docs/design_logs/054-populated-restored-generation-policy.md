# 054 — Populated restored-generation preservation policy

The separate offline generation is a private copy of the reviewed mapped DB.
The immutable `source.db`, archive and staged artifacts retain original history.
No schema migration or new lifecycle value is needed for this policy.

Existing sticky pause suppresses Tower auto-start, agent smoke and reconnect;
private restored construction additionally requires retained custody and fenced
admission. Copied lifecycle labels alone do not demonstrate replay. In particular,
`orchestration_operations` is request/response and idempotency history, not a
startup work queue. Preserve all operation IDs, statuses and serialized payloads,
including accepted/queued/submitted receipts. They describe old requests; they
are not permission to retry or dispatch them. This decision adds no retry path.

Running QA and memory-consolidation rows lost their executors. In the new copy,
change only `qa_loop_runs.status` from running to failed and
`memory_consolidation_runs.status` from running to error, both existing terminal
states. Keep output, failure counts, entry counts, relationships and timestamps;
do not fabricate successful completion or a finished_at observation. Passed,
failed, done and error histories remain exact. Associated PR/CI/QA labels remain
historical observations; no QA loop is started by the offline materializer.

Machine-owned `usage_source_offsets` retain every source key, external session
identity, byte/token high-water mark and timestamp as inert history. Clearing or
resetting them could double count old usage. They are neither mapped repository
paths nor permission to discover/read an old machine's files. Normal startup now
applies the existing `agents_paused` / `replacement_pending` conditions before
starting Codex usage sync and memory cron. Inspection showed that Codex polls
files immediately and cron can schedule a startup consolidation even though the
agent admission fence is closed. These are service-start corrections, not a
claim that operation receipts were being replayed. Ordinary unpaused startup
continues to start both services. No resume toggle or new service is introduced.

The existing generation transform remains otherwise unchanged: session handles
and active flags are cleared; unfinished tasks/graphs/assignments become
blocked/error/failed; requested/running helpers become cancelled. Completed work
and helper history remain exact. Assignment artifact paths/readiness, acceptance
messages/times and helper metadata/output are historical evidence, never delivery
authority. Feature flags are retained data (current consumers expose CRUD, not
startup settings); enabled/metadata values do not override pause. Every config
row is excluded from the new generation, with no YAML copy or safe-key allowlist.
Secrets can still exist in preserved inert artifacts; this is not sanitization.

The populated fixture uses two projects, with q detached both from SQL NULL and
from a non-NULL old repository in separate cases. Only p is mapped. All context
scopes, restricted/position/updated_by metadata, typed path rewrites, detached
values, text/complex JSON, global/project memory and nontrivial embedding BLOBs
are compared through archive → review → generation. Every durable table is
populated (including FTS shadow storage); exact row equality admits only the
explicit mapping and interruption/config differences. FTS queries still find
all memory rows without an embedding/index rebuild. Source homes and archives
remain byte-identical. Reference paths are lexical only and external files are
not bundled or checked. Review denies mutation; both prepared homes retain
ordinary-startup blockers. A separate mocked lifespan fixture verifies paused,
replacement-pending and ordinary startup without running real services.

This bounded correction does not disable all normal background services, prove
installed activation acceptance, change native custody/journals, or authorize
lost-custody recovery. General populated lost-custody reconciliation remains a
separate design gate. Astra owns independent review and the next restore gate.
