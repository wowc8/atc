# Native maintenance intent crash blocker

This bounded prerequisite connects the existing `Lifecycle::execute` to a write-once
native intent journal through `Backend::begin`. The production `NativeAdapter`
requires its startup-bound journal before fencing. Ordinary desktop startup checks
`<native home>/.atc/maintenance-intent.json` before log creation, spawn reservation
or sidecar construction. Any entry, including an empty/corrupt file, directory or
dangling symlink, refuses startup with `maintenance_recovery_required`.

## Contract

The fixed version-1 JSON record is capped at 1024 bytes, carries purpose and current,
candidate and rollback owner-local generations, and explicitly records
`checkpoint: unavailable` and `activation_allowed: false`. Generations are not
persistent backend identities, DB ownership or readiness evidence. Intent is
created exclusively with mode 0600, written and synced, then its existing parent
directory is synced **before** fencing. Failure retains any partial entry and never
continues the transaction. Existing records are never overwritten, adopted,
replayed, repaired or removed automatically. Fixed size bounds allocation and IO
volume, not wall-clock latency of a stalled filesystem. Invoke transaction work on
a blocking worker rather than an async executor thread.

This is an immutable intent checkpoint of the transaction's existence, **not** a
payload/DB backup checkpoint or a multi-stage resumable journal. It intentionally
has no completion/clear API: after any attempted production transaction, explicit
future recovery is needed. Removing a marker is not a supported recovery protocol.
The trusted same-UID native directory must not be concurrently renamed or modified
by an adversary; this record is a conservative blocker, not a second lock/authority.

## Scope and remaining gates

Normal native provisioning installs the journal path, but no trusted UI/IPC entry
point invokes maintenance and no update/restore action is enabled. Existing adapter
stop, universal lease, real checkpoint, paused startup/readiness, rollback and
handoff methods continue to refuse. `Backend::begin` defaults to a no-op for existing
synthetic/protocol adapters; only the production native adapter enforces this
filesystem record. Python/CLI server starters consume it through the existing
pre-settings recovery gate (see below). This is still not a universal durable
admission fence and cannot authorize mutation.

## Python/CLI startup consumption

`atc.backup.review.review_home()` checks the user's `~/.atc/maintenance-intent.json`
(the native location) and `<ATC_HOME or cwd>/.atc/maintenance-intent.json` before
settings or normal resources. Changing cwd/ATC_HOME cannot evade the native marker.
Every entry refuses, without parsing, adoption, repair or removal; IO uncertainty
fails closed. Supported starters are `atc-server` (`api.app.main`), `python -m atc`,
uvicorn `atc.api.app:create_app --factory` (also explicit-settings calls), and the
packaged / `python -m atc.server_main` sidecar. The sidecar checks before uvicorn.
The `atc` CLI is an HTTP client, not a local backend starter.

Owned native transport provisioning does not reserve intent; lifecycle begin does.
Therefore ordinary owned-child bootstrap passes when the marker is absent.
Inherited socket/owner environment never exempts unresolved intent. There is no
new owner, lease or activation authority. This closes the supported alternate
starter bypass, not concurrent-writer exclusion or check-to-start races. Trusted
home/filesystem identity remains an assumption.

PR369 universal ownership and PR374 quiescence are deliberately not imported.
Before enabling operations, reconcile the universal canonical DB/home owner with
this existing lifecycle, add authoritative independent-input exclusion and all
DB-user shutdown, bind a real durable checkpoint to complete artifact/DB identities,
implement progress/uncertain-outcome recovery and make every supported starter
respect the same persistent recovery state. Paused exact-generation readiness,
rollback and installed-artifact acceptance remain separate gates.

## Validation

The serde-only `tests/native-maintenance` crate compiles the actual production
journal/adapter/lifecycle modules. Regressions cover private bounded valid records,
no-clobber bytes, overflow, malformed entries and dangling symlinks, startup refusal,
and the real lifecycle persisting intent before an owned-channel timeout while
mutation/checkpoint remain refused. Full desktop packaging/startup is not proved by
this crate. No real home, database, agent or application restart is required.
