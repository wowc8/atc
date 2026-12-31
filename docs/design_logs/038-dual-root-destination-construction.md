# 038 — Exact dual-root paused destination construction

The private restored factory may construct the selected paused destination while
its stopped live source retains the required maintenance intent. This is not a
general restored-home exemption and grants no later activation authority.

The existing native source owner, after checkpoint integrity validation, passes
its retained canonical source lock descriptor and exact source checkpoint and
manifest digests only to its destination replacement. Ordinary replacement
commands explicitly remove these source environment fields. The descriptor is
made inheritable only in the forked child; parent custody is unchanged.

Before normal app construction the backend validates canonical source descriptor
identity, retained flock, exact operation/transaction/destination receipt,
old/old+1/old+2 integer generations, stopped/checkpointed phase, paused/no-resume
policy and native-bound checkpoint/manifest digests. Source metadata snapshots
and regular checkpoint artifacts are rechecked when the universal guard consumes
this construction-scoped capability. Native validates app-bundle checkpoint graphs
before granting authority; this is a live trusted-owner boundary, not independent
adversarial filesystem or crash-replay authentication.

Only the exact source intent in that context is admitted. Cleanup markers are
never exempt; unrelated native roots, ordinary factories, stale snapshots and
lost/replaced leases refuse. The ContextVars reset on success and failure. The
source intent, staging reservation, destination blockers, and checkpoint remain
untouched. Admission stays fenced and agents paused; HOME is never changed.

This fixes destination construction only. Destination ownership transfer, durable
selection, explicit activation and coordinated completion remain separate
unfinished integrated work. Local Python execution can still be denied by the
execution layer; hosted PR coverage must not be described as local acceptance.
