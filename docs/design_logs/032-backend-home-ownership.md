# 032 — Backend home ownership prerequisite (bounded author slice)

Normal application factories, CLI startup, packaged uvicorn factory startup and
standalone recovery-review factories now acquire a nonblocking POSIX flock before
settings or inventory/migrations. The lock is a persistent, never-unlinked file
in the canonical home's parent; review-home contents remain unchanged. Duplicate
owners fail before configuration. Orderly lifespan shutdown releases ownership
only after existing resource shutdown finishes. Normal startup/shutdown failure
retains ownership until process exit; known review validation errors release after
the read-only inventory connection has closed. This deliberately favors safety
over in-process restart availability.

`GET /api/readiness?instance_id=...&generation=...` requires exact owner identity
and completion of lifespan startup. Missing/stale identity yields 503; successful
readiness is no-store. The response includes discoverable current identity even
when the query is missing. Identity is canonical-path-scoped (UUID5), NOT a durable
portable restored-instance identity. Generation is a fresh UUID per owner, NOT the
native owner's integer generation or the review marker's persistent generation.
Review health retains its existing marker identity and boot ID; readiness describes
the process lease separately. Review runtime remains disabled and mutation routes
and WebSocket handshakes remain denied.

Normal settings load from the owned home. After canonicalization, a database's
parent must equal the canonical owned home, not merely be contained in it. Thus
every admitted canonical DB has exactly one possible home lock. This also prevents
an ancestor normal backend from writing a descendant review home's `atc.db`.
Admission fails before normal app/resource construction, regardless of owner order.

Custom filenames and relative or absolute paths resolving directly in the home
remain supported. Nested DB paths (including symlink aliases into a child) and
external paths are now deliberately rejected: the former containment rule allowed
two nested homes to own one DB. For a nested database, stop the backend and configure
its containing directory as ATC_HOME with settings there; do not relocate live DBs
or bypass review/staging markers. Review remains fixed to its home's regular
`atc.db`, with no lock or sidecar writes inside the review home. This is a safe
confinement boundary, not an arbitrary-path database lock registry.

## Limitations and missing acceptance gates

This is not updater/restore activation, drain, checkpoint, rollback or native
adapter integration. The native maintenance adapter stays unavailable; live restore
and signed updates stay disabled. No agents are paused/resumed/restarted by this
change; persistent recovery REVIEW MODE remains intact.

Trusted local directory and cooperating backend versions are required. Old
backends, offline tools, hostile directory mutation, hardlinked database aliases,
network-filesystem flock semantics and inherited-fork ownership are not covered.
The parent must be writable. Never delete or replace a live lock file. A constructed
but unstarted app owns its lease until explicit close/process exit. Transport-only
fixtures now use disposable per-test homes and explicitly close clients and their
unstarted-app leases. Home teardown verifies lock reacquisition, so isolation cannot
hide descriptor leaks. Lifespan-running fixtures must instead rely on orderly
resource shutdown; they must not explicitly unlock after failed startup/shutdown.

Focused tests use disposable HOME/ATC_HOME and explicit checkout PYTHONPATH:
subprocess contention/crash release, canonical aliases, duplicate-before-settings,
normal factory readiness/restart identity, orderly resource-close ordering, failed
shutdown retention, and real recovery inventory/route denial/byte preservation.
The full normal production startup/resource shutdown has NOT been exercised:
normal lifecycle services are replaced by an owned test context to avoid touching
agents. The confirmed legacy CORS lease leak is fixed: CORS, health, lazy Tower
start, recovery review/wizard and ownership focused suites pass together (75 tests),
including unstarted readiness denial and lock reacquisition after fixture teardown.
`evidence/backend-home-ownership/regression-{tests,static,provenance}.log` records
fresh validation; `legacy-tests.log` preserves the original failing reproduction.
Ruff lint/format, strict mypy for changed Python files and diff whitespace checks
pass. Full CI, independent review and packaged launch/shutdown acceptance remain
merge gates; no production services or native adapters were exercised.
