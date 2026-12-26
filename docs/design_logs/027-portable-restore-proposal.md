# 027 — Proposed staged cross-machine restore

**Status: slice 1 read-only archive inspection and a pure slice 2 path-planning
contract implemented; portable restore remains unimplemented and disabled.**
PR #353 supplied only the snapshot foundation.

## Slice 2 bounded pure planning contract

`atc.backup.planning.plan_paths(inventory, decisions, chosen_local_roots,
root_mappings=())` returns an immutable, JSON-serializable-via-`dataclasses.asdict`
`PathPlan`. It performs **zero IO**, including no existence, resolve, stat or
symlink probes even inside selected roots. It does not duplicate or change the
slice 1 inspection module. This is a trusted-caller domain contract, not an
archive-to-plan adapter, HTTP/CLI endpoint, dry-run UI, or approval token.

The caller must supply the **complete reviewed typed inventory**, including
projects with NULL repository paths, and explicitly assert `complete=True`
(default false) and the supported schema policy. These declarations are not
verified artifact identity or schema evidence. The capped slice 1 reference
report is deliberately **not** accepted as a complete inventory: a later adapter
must collect every project and context scope from the validated artifact and bind
the plan to it without trusting these declarations. No additional archive reader
is introduced in this slice.

Every supplied project requires exactly one explicit `map` or `detach` decision;
missing, duplicate and unknown IDs fail. Mapping requires a canonical absolute
POSIX destination inside an explicitly chosen local root. Detach has no destination
and retains the original repository value for review. It is **not** an implemented
persistent detached/paused state. Root source/destination overlaps, selected-root
overlaps, and project destination equality/prefix collisions fail conservatively,
including case-folded and NFC Unicode collisions. Nested generic source mappings
are rejected rather than silently choosing precedence; an explicit per-project
choice overrides a generic mapping only for context owned by that project.
Windows/relative/noncanonical paths remain unresolved review items (destinations
are rejected); this slice does not claim cross-platform path support.

Global, project and session context have explicit scope/ownership validation.
Only scalar JSON strings in typed `file`/`path` entries can produce component-boundary
mapping candidates. Complex JSON, unmapped paths and unknown formats require
review; other entry types are untouched. Detached project context stays detached,
even with a generic root mapping. Original serialized values and identities are
retained; prompts, memories, historical paths, assignment artifacts, configuration
and arbitrary JSON/text are never searched or blanket-replaced. Assignment
artifact history remains untouched, not reclassified as a live file target.

All candidates say `availability=not_checked`. Source DB/archive, complete
history, unknown tables and embedding bytes are not opened, filtered, rewritten
or copied; the plan declares whole-database/history preservation, not selective
project import. `activation_allowed` is the literal **false** with unconditional
blockers for artifact binding, availability/symlink/access checks, staged runtime
reset, and new-home paused recovery/restart coordination. Mapping success is
never readiness or dispatch consent. New-home paused recovery remains the goal,
not a delivered feature. API/UI restore remains disabled.


## Slice 1 implemented contract

`await atc.backup.inspection.inspect_archive(Path("backup.atcb"))` returns a
JSON-serializable report (`report_version=1`, `coverage_policy_version=1`). This
is a service-library function, not a new HTTP/CLI/UI restore surface. It reuses
026's strict v1 member/size/integrity/foreign-key validation and writes only to a
private disposable scratch directory. It never accepts a destination DB/home,
opens the runtime DB, applies YAML, runs migrations, fetches repositories, calls
providers, rewrites paths/IDs, or resets/activates sessions. Scratch is removed on
success/failure; source archives and all stored tables/IDs/embedding bytes remain
unchanged. Reports can expose sensitive paths; callers must keep them private.

The report includes source/inspector app versions, SQLite `user_version`, exact
migration ledger, every table's count/columns (including FTS shadow/extension
tables), unknown/missing tables/columns and compatibility blockers. Manifest
metadata is cross-checked against the DB, not trusted as schema proof. A fixed
reviewed `inspection_schema_v1.json` pins the fresh migrated catalog at this
slice's base (`93ad9f5`), user_version **0**, and the complete ledger through
`021_task_graph_completion_metadata.sql`. Catalog SHA-256 covers all SQLite schema
objects including constraints, indexes and triggers. No migrations are executed
to derive compatibility during inspection. Tests migrate only disposable fixtures.
Changing support requires a reviewed policy/fixture update, not relaxing checks.

Support is intentionally **exact-current-schema only**: older/incomplete, newer,
unknown ledgers, changed user_version, extension tables/fields/objects, or catalog
drift return `schema_compatibility.status=blocked`; malformed archives/databases
raise `ValueError`. Even semantically equivalent historical SQL may be blocked.
A supported schema is only an inventory classification: `activation_allowed` is
**always false**, independently of schema support. App-home/generation identity,
persistent paused review mode, runtime reset and restart coordination remain
blockers. This report is not an approval token or an artifact-bound restore plan.

Coverage is `sqlite-all-tables-v1`, with optional YAML **reference-only, never
applied**. External repositories, root AGENTS.md/CLAUDE.md, deployment instructions,
context files/attachments, transcripts and tools/credentials are explicitly
**NOT bundled**. The typed reference inventory covers project repo paths,
repo-root instruction *candidates*, global/project/session file/path context
entries (original serialized value), and task-assignment artifact paths. Each
reference has `bundled=false`, `availability=not_checked`; no external paths are
probed, so source-machine existence is never confused with destination readiness.
Only 1,000 reference details are returned, with total/truncation explicitly
reported. Unsupported catalogs are inventoried but their path fields are not
interpreted. Arbitrary text/JSON/config/history and deployment manifests are not
recursively searched; omissions do not imply absence of dependencies.

Limits: this is a local trusted-operator library gate, not an untrusted-upload
sandbox. It inherits 026's 8 GiB declared archive/member limit and 1 MiB metadata
limits; no new hard CPU/decompression deadline, disk quota, operation journal,
file availability scan, mapping, migration, activation, API, or UI is supplied.
Do not expose it as an upload service without those separate safeguards. All
remaining sections describe future restore work, not capabilities of inspection.

The current contract remains [026](026-backup-safety.md): database snapshots,
reference-only YAML, no bundled external files, an HTTP 409 live-restore endpoint,
and a new-target-only offline database recovery primitive. This document does not
turn that primitive into an application-compatible portable restore.

## Goals and non-goals

Recover durable projects, scoped/global context, memory, task history, and settings
onto another computer without attaching to source-machine runtimes or silently
losing external-file dependencies. Never overwrite an active database. Retain the
source archive and old destination generation for rollback.

Do not archive repositories, HOME, entire project trees, or every referenced path
by default. Do not infer user consent from a stored path. Database contents may
already contain secrets; do not market an unencrypted snapshot as secret-free.
Do not silently merge source and destination databases in the first version.

## 1. Explicit coverage and compatibility inventory

First build a read-only inventory/report with a versioned format. Record the app
version, exact migration ledger, DB schema version, coverage policy, and omitted
external dependencies. Distinguish data stored in SQLite from path references,
external context files/attachments, repositories, transcript files, and tools.
Report missing files and unknown extension tables/fields instead of assuming they
are portable. Enforce a supported source/target migration range; unknown newer
schemas and downgrades block activation. Migrate only a staged copy through
reviewed append-only migrations, then validate integrity and foreign keys again.

Default coverage stays DB plus optional filtered config reference. An optional
future file bundle requires **user-defined coverage**: selected roots/files,
include/exclude rules, size limits, and a preview of included/skipped/missing
files. No broad repository archiving without explicit user coverage. Do not follow
symlinks outside selected roots; reject device/FIFO/link archive entries and path
escapes. Treat external-file consistency separately from the SQLite snapshot:
freeze selected files or detect changes and fail/report them rather than claiming
one atomic filesystem/database point in time. Keep v1 readable; any richer bundle
gets a new format with explicit member and resource limits.

## 2. Inspect and plan, without side effects

A proposed inspect/plan interface accepts a private staged archive and destination
instance identity. It validates members, format, sizes, DB integrity, compatibility,
and coverage in a constrained worker before showing a dry-run report. It must not
start providers, fetch repositories, execute hooks, apply config, or write to the
active DB. Uploaded archives and operation reports remain private and expire.
Use a stable operation ID and bind approval to the exact staged artifact and plan;
changes after approval invalidate the plan. Resource deadlines and disk quotas
must cover decompression and SQLite validation, not just declared member sizes.

The initial mode is a new destination generation, not in-place overwrite/merge.
If a destination already has data, explicitly select replacement of its active
generation after maintenance shutdown and preserve it intact; no implicit merge.

## 3. User-approved, typed path mapping

Inventory path-bearing fields by schema version and meaning. At minimum,
`projects.repo_path`, typed file/path context entries, attachments, and relevant
runtime/config locations require classification. Inventory global and project
context, not just the currently selected project. Do not blanket-replace strings
in prompts, JSON blobs, memories, logs, URLs, or historical evidence.

The UI asks for source-root → destination-root mappings and per-project overrides.
Apply component-boundary/longest-root matches, not string-prefix replacements.
Resolve and verify destinations locally, detect ambiguous overlaps, symlink
escapes, case collisions, nonexistent roots, access failures, and two roots mapping
to one destination. Never copy/overwrite existing external files automatically.
For explicit bundles, stage files into fresh selected roots and surface conflicts;
for unbundled files, let the user supply them separately and validate availability.
Unknown path-bearing schemas block automatic activation pending a reviewed policy.

The approval report shows every rewritten path, untouched historical value,
missing dependency, and skipped item. Required missing repositories/context files
block activation unless the user explicitly selects a supported detached/unavailable
state that prevents dispatch. Revalidate the approved paths immediately before
activation. Keep original values and the mapping audit in the recovery report.

## 4. Reset runtime bindings in the staged database

Keep domain IDs and history stable; change only through a schema-versioned,
transactional recovery transform. Inventory actual current fields before coding:

- Clear source host, tmux session/pane, PID/socket/tunnel references, provider live
  session/thread/reconnect handles, readiness/alternate-screen state, and similar
  machine-owned bindings. Archive old bindings as history, not reconnect targets.
- Preserve sessions and completed task history, but transition formerly live
  sessions to a reviewed stopped/interrupted recovery state using lifecycle rules.
  Clear Tower/Leader active runtime pointers without deleting their history.
- Reconcile in-flight task assignments, dispatch leases, QA loops, pending
  orchestration operations and retries. Mark uncertain execution interrupted or
  requiring review; do not report it completed or replay it automatically. Preserve
  completed results and ownership history. Any new state requires an append-only
  migration and transition tests, not invented ad hoc status strings.
- Disable auto-start, auto-accept, timers/dispatch, and reconnect until explicit
  post-restore approval. Preserve unsupported legacy provider selection as data;
  show an actionable compatibility block, never silently convert providers.
- Keep machine-local credentials/executables from the destination or request
  reauthentication. Do not apply source YAML or DB-backed runtime configuration
  wholesale. Classify DB config keys with an allowlist and show excluded settings;
  unknown machine-binding settings block unattended activation.

Validate referential integrity and lifecycle invariants after this transform.
Preserve embedding bytes/history; rebuild derived indexes only in staging when a
supported target model requires it, and report actual changes/failures explicitly.

## 5. Restart coordinator and recoverable activation

Implement a durable operation journal outside both database generations, owned by
the desktop supervisor or explicit offline CLI coordinator (not an HTTP request
that replaces its own DB). Proposed states:

`inspected → approved → staged → quiescing → stopped → activated → verified`

with explicit failed/aborted/rolled-back states. Every transition is idempotent,
records the operation/generation identity, and has a documented crash recovery
rule. Serialize restores and acquire an exclusive per-instance maintenance lock.

1. Stage the compatible, mapped, runtime-reset generation in a private directory
   on the destination filesystem. Fsync its files and required directories; test
   supported filesystem semantics. Reject symlinks and no-clobber conflicts.
2. Enter maintenance mode. Refuse new dispatches/writes, stop auto-backups and
   schedulers, drain queued DB writes/event handlers, stop owned providers with a
   bounded policy, and close DB pools, streams, watchers, and caches. The supervisor
   confirms process exit and exclusive ownership. Unknown writers or a failed
   shutdown abort cutover; never bypass these checks by deleting WAL/SHM files.
3. Publish only to a fresh generation directory using no-clobber primitives. With
   the old backend stopped, durably update the supervisor's active-generation
   pointer through a tested atomic protocol. Retain the old generation and its
   sidecars together. This active-generation mechanism is new work, not an
   existing capability of `BackupService.restore()`.
4. Start a fresh backend in restore-verification mode against the new generation.
   Recreate services and invalidate frontend queries/terminal owners; prevent
   reconnect to source sessions, provider spawn, hooks, and dispatch. Verify
   schema/lifecycle invariants, inventory paths, settings, and scoped/global
   context. Frontend reconnects only after a generation-aware readiness signal.
5. Mark verified only after health checks and the user sees the coverage/missing
   dependency report. Resuming orchestration requires a separate explicit action.
   On failure, stop the new backend before atomically reselecting the preserved old
   generation. Never claim rollback succeeded until old-generation readiness is
   verified. On coordinator restart, read the journal and deterministically finish
   or roll back; do not guess from filenames or restart both generations.

For an external backend not owned by the desktop shell, require an equivalent
operator-controlled offline handshake; do not pretend the UI can stop it safely.

## Delivery slices and acceptance gate

1. Inventory/coverage report and schema compatibility tests (read-only).
2. Path-mapping planner and dry-run UI; no runtime activation.
3. Staged migration/runtime-reset transformer with complete invariant tests.
4. Supervisor generation activation/journal/rollback and fault injection tests.
5. Wizard integration only after all preceding slices pass acceptance.

Acceptance uses separate temporary HOME directories with different usernames and
root layouts. Exercise populated migrated databases (unknown-table policies,
global/project context, memory/embeddings, tasks/assignments, sessions/config),
missing/unbundled files, explicit small file coverage, malformed/oversized bundles,
path collisions/escapes, credentials, schema mismatch, low disk, unsupported hard
links, concurrent restore, failed drain, startup failure, and crashes at every
journal transition. Assert source/old DBs and external files remain unchanged,
no stale runtime reconnect or automatic dispatch occurs, and rollback is verified.
Require macOS packaged-shell acceptance, then separately validate other supported
platform/filesystem combinations. Only after these gates should the restore UI be
enabled and portable recovery advertised. Seamless cross-machine restore is not
completed by the current PR.
