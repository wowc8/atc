# Persistent recovery review-home gate (Proposal 027 foundation)

This is a **new-home review startup foundation**, not portable restore completion.
The existing restore operation remains disabled. There is no activation endpoint,
marker-writing endpoint, path application, archive publication, drain coordinator,
or existing-home replacement in this slice.

## Offline provisioning contract

A trusted future provisioner must exclusively own a fresh private home and publish
an offline, fully checkpointed `atc.db` plus `.atc-review.json` before launching ATC.
Do not point review mode at a live database or source home. The marker is:

```json
{
  "version": 1,
  "mode": "review",
  "instance_id": "11111111-1111-4111-8111-111111111111",
  "generation": "22222222-2222-4222-8222-222222222222"
}
```

The provisioner must generate new canonical UUIDs for the destination instance and
recovery generation; these example values are not production identities. The
server does not reuse session, tmux, source instance or provider identities.
`ATC_HOME` selects the home; without it, the current working directory is checked
(the existing desktop server's data-directory convention). The normal app's
settings resolution is unchanged when no marker exists. This is not a general
normal-app `ATC_HOME` settings feature.

Both `create_app` and the CLI entry check the marker before loading settings,
Sentry initialization, router registration or the normal lifespan. Marker presence
is detected even for broken symlinks; malformed/unsupported markers fail rather
than falling back. Review startup never runs migrations, cleanup, reconnect,
provider detection, Tower auto-start, PTY, resource/token/GitHub monitoring, memory
cron or backups. Normal app behavior is otherwise unchanged.

## Restricted surface and identity

Only `GET /`, `GET /api/health` and `GET /api/review` are available. Every other HTTP
method/path is denied; all WebSocket handshakes are rejected before acceptance.
Normal routers and their dependencies are absent, not merely hidden by the UI.
In particular, frontend Tower/Leader auto-start POSTs and terminal socket messages
cannot reach runtime dispatch. The backend root provides a small static review
page; this is not yet an integrated desktop React recovery screen.

Health returns persistent destination `instance_id`, `generation`, `mode=review`,
`runtime_enabled=false`, and a per-app `boot_id` that changes on restart. Review
GET adds all exact-current database table row counts and project/context metadata.
External file availability is explicitly **not checked**; no source paths are
followed. No historical session identity is interpreted or returned. No API can
turn review mode off. The in-process restricted app stays restricted even if an
administrator modifies the marker; offline marker/home changes remain a trusted
administrative boundary, not an activation workflow.

## Fail-closed database boundary

The database must be a regular non-symlink file with no WAL, SHM or journal sidecar.
SQLite uses `mode=ro&immutable=1`, query-only mode, and untrusted schema mode;
connections close before serving. Catalog digest, migration ledger and user version
must exactly match the reviewed inspection JSON policy. `quick_check` must pass
and `foreign_key_check` must return no violations: structural integrity alone does
not validate project/session or other stored relationships.
Unknown/newer tables, altered catalogs, or ledgers block startup without migration,
repair, deletion, or data loss. All tables and opaque history/embedding bytes remain
in place. The deployment owner must keep this home offline/exclusive: immutable
SQLite deliberately does not provide live-writer coordination. Future provisioning
must enforce that ownership and atomic publication before this gate is used.

PyInstaller explicitly collects `backup/*.json`, including the inspection policy.
Frozen executable acceptance and artifact provisioning are separate remaining gates.

## Next separate gate: offline archive-to-new-home staging (not implemented)

This gate needs its own dependent PR and independent review. Do not compose the
existing capped inspection report and caller-declared planner inventory into an
apply path: neither establishes complete artifact binding. Required acceptance:

- Validate the `.atcb` and exact schema/ledger, including relational integrity;
  derive a complete inventory directly from the validated extracted DB, with no
  report-detail cap. Bind approval to the exact artifact, full inventory, explicit
  map/detach decisions, chosen roots and mapping-policy version; reject stale,
  missing, duplicate, unknown or otherwise invalid decisions.
- Create a fresh, never-existing destination home under a trusted offline parent.
  Reject existing directories, files, symlinks and target SQLite sidecars; do not
  adopt an empty existing home. Use restrictive permissions, exclusive creation,
  no-clobber publication and file/directory durability barriers. Source archive,
  source home, settings and external repositories must remain unchanged.
- Preserve the exact extracted source DB separately from a whole-database working
  copy. Keep every SQLite table, historical record and opaque embedding. Apply
  only approved project repository and typed serialized-context path changes;
  retain original serialized values and ownership in a persistent mapping audit.
  Never blanket-replace paths in history, text, configuration or arbitrary JSON.
  Reject unsupported or ambiguous global/session ownership explicitly rather
  than omitting records or guessing an owning project.
- Persist an incomplete-staging marker immediately on creation. Startup must
  reject incomplete homes **before** normal settings/runtime startup, including
  interruptions before a review marker exists. Publish and durably sync the
  persistent `.atc-review.json` **before** the working DB becomes app-readable.
  Only remove the incomplete marker after durable completion. Resume must fail
  closed on incomplete/foreign/stale state; never silently adopt it or fall back
  to normal startup. Define any supported resume protocol explicitly.
- Test full-table/history/embedding preservation, original/audit retention,
  artifact-bound approval, invalid decisions, beyond-cap records, ownership
  rejection, existing destinations and dangling sidecars. Inject failures at
  every publication boundary and prove no normal startup, correct markers,
  no-clobber behavior, restart isolation and byte-identical source material.

No runtime launch, activation, existing-home cutover, source configuration apply,
external-file restore, or complete desktop restore claim belongs in this gate.
The startup foundation in this PR alone does **not** yet recognize an incomplete
staging marker; no staging writer may be added without that startup safeguard.

## Tests

`tests/unit/test_recovery_review.py` uses temporary migrated synthetic homes only.
It verifies blocked config/runtime entry points, marker/restart identities, exact
schema inventory, byte-for-byte home preservation, every normal OpenAPI route
across nine methods, unknown routes, WebSockets, malformed markers, symlinks,
sidecars and unknown schema/version/ledger failures. The standard normal-app
health, lazy Tower start and CORS tests remain part of the focused regression run.
