# Offline fresh-source recovery (restricted empty-runtime path)

This is an explicit local recovery operation, not crash replay or process adoption.
When desktop custody has been lost, the old source and destination remain blocked.
This command can prepare a **new** paused home from a preserved pre-restore source
database. It never repairs, selects, starts, or unblocks either original home.

## Preconditions and limits

- All paths must be absolute/canonical. The new output must not exist or overlap
  either original home; its existing parent must be user-owned and private (0700).
- Both original canonical backend lock files must already exist and be exclusively
  acquirable. Never remove lock files or kill an unknown process to pass this check.
- Source transaction/checkpoint IDs, destination binding, generation, database size
  and SHA-256 must agree with the preserved checkpoint (or its single retained
  history location). Do not hand-edit evidence to make a refusal pass.
- Source, destination, and the checkpoint database must contain **zero sessions and
  zero provider helper runs**, including historical rows. SQLite sidecars, ambiguous
  metadata, symlinks, incomplete databases, or mismatched evidence are refused.
- This uses the existing local cooperating-writer/lease trust boundary. Marker
  files and digests are evidence consistency, NOT proof of a vanished process's
  identity, group exit, or inherited native authority. No old process is adopted.
- Only the database is copied. Source filesystem settings, executable payloads,
  credentials and destination changes are not imported. Existing offline paused
  transformation clears copied runtime/configuration state. This is intentionally
  restrictive and is not a general recovery option for an actively used home.

## Explicit operator invocation

With the checkout/package's supported Python environment (or selected sidecar with
its equivalent `--recovery-fresh-source` dispatch):

```sh
python -m atc.server_main --recovery-fresh-source \
  --source /absolute/preserved-source \
  --output /absolute/private-parent/new-home \
  --operation EXACT_OPERATION_ID \
  --transaction EXACT_TRANSACTION_ID \
  --confirm-discard-destination
```

The flag explicitly consents to recovering source data without destination changes.
Missing consent or an old owner still holding either lease refuses the operation.
Success prints a `fresh_source_prepared` receipt with `agents_paused: true` and
`auto_resume: false`. This is preparation, not activation acknowledgement.

Only after success may an operator explicitly start a normal backend using that
new home through the existing `ATC_HOME` startup configuration. The normal factory
loads the durable paused policy before services start; readiness/health does not
resume agents. Automatic desktop selected-home switching is not implemented by
this command. The original desktop route remains unchanged and may still refuse
startup. Do not delete its blockers as a workaround.

A late write/validation failure retains output staging/reservation blockers. Never
overwrite or automatically retry partial output. Keep evidence and investigate;
a different fresh output requires a new explicit operator decision. The CLI does
not itself select or launch a home.

## Restricted desktop selection (local implementation; not installed acceptance)

Settings and the startup recovery status surface expose **Recover into a fresh
paused home** only when desktop custody is unavailable. The native commands refuse
any retained/reserved child, review, maintenance owner, or quit operation. Supply
canonical source and exact operation/transaction IDs, then explicitly consent to
preparation/selection. A separate confirmation requests desktop relaunch. No
relaunch or agent resume happens automatically.

The installed adjacent sidecar is invoked with a 120-second deadline, a bounded
64-KiB receipt, and no maintenance credentials. Before spawning, a private durable
attempt record reserves the one attempt. Timeout/error/invalid receipt retains the
attempt record, captured receipt and any output; both replay and startup selection
are blocked. Do not delete these files or retry speculatively. Only this freshly
spawned worker group is stopped on timeout, never either original runtime.
Successful validated selection is exclusively written and synced before the
attempt record is removed and the directory synced. Startup validates root inode /
device, anchor, pause policy and absence of incomplete markers; it uses ordinary
native startup and a new home lease, not inherited custody.

**Legacy whole-user-home layout:** the default desktop store beneath application
data still cannot overlap either preserved home. For a source rooted at the
entire user home, configure a durable **external** store before opening the
desktop. No overlap rule is relaxed and neither original home is relocated or
unblocked.

### Persistent native selection (recommended for Finder)

On the shared Settings/startup recovery surface, open **Recover into a fresh
paused home**, enter the absolute canonical **Durable recovery store**, then click
**Save durable store for future launches**. This is explicit consent to persist
one desktop launch preference under the existing app-data directory:
`launch-preferences/fresh-store.json` (0600 in a private 0700 directory). Unlike
the environment-only method below, this deliberately writes small launch metadata
inside your user home; it does not edit original backend config, routing, intent,
leases or blockers. If preserving every byte beneath that home is required, use
the environment-only method instead. No recovery/preparation/relaunch happens
when saving; those require their own separate consent.

The chosen store must already exist, be empty, canonical, private and owned by
you. Provisioning/chmod is still an operator step; the app never takes ownership
of uncertain entries. The native command refuses a retained desktop runtime,
review/maintenance/quit activity, a configured environment override, a previous
saved setting or any nonempty default recovery store. Switching and migration
are intentionally unsupported. A failed/uncertain save is not automatically
retried. Store/original-home overlap is still rejected before preparation writes
any attempt or launches its worker.

The saved setting is read by the SAME resolver on preparation, consented relaunch
and ordinary Finder/login startup, without a shell variable. Anchor and store
inode/device are checked every time. Missing/unmounted media, changed permissions,
symlinks, replaced directories, malformed preferences and an environment override
that disagrees with the saved path fail closed, never silently choose a new store.
Reconnect the original media; do not delete configuration, attempts or blockers to
force startup. Back up both the preference and external store; this is not an
automatic media relocation or populated-runtime recovery feature.

### Environment-only external-store configuration (unchanged fallback)

1. Provision an existing directory outside BOTH original homes on durable local
   storage (for example `/Volumes/Recovery/ATC-501`). It must be owned by the
   current user with no group/other permission bits (0700 recommended). Use its
   absolute canonical path, not a symlink, `..`, or a mount alias. The application
   does not create or chmod an explicitly configured store.
2. Launch the actual desktop executable with that store in its environment:

   ```sh
   export ATC_FRESH_RECOVERY_STORE=/Volumes/Recovery/ATC-501
   /Applications/ATC.app/Contents/MacOS/ATC
   ```

   Use the executable name of the installed bundle if different. This is an
   operator launch configuration, not a command to run against a live desktop.
   Quit through the normal owned lifecycle first; do not kill unknown processes.
3. In startup recovery, supply the canonical original source and exact IDs,
   explicitly prepare/select the fresh paused home, then separately consent to
   relaunch. Startup, preparation and relaunch all use the same configured store.
   The store holds the attempt, receipt, selected-home record, new home and its
   lease; no discovery pointer is written beneath the original user home. The
   newly selected backend child uses `HOME` and `ATC_HOME` set to its new home:
   normal factory guards therefore inspect that separate namespace, not an
   exemption for old blockers. The desktop anchor and ordinary launches retain
   their original HOME. Original user filesystem configuration/credentials are
   not imported; provider setup must be handled separately, never auto-resumed.
4. Keep this exact environment setting for **every subsequent launch**, including
   after OS login. Direct executable launches inherit it; Finder launches need not.
   This implementation does not install a login item or modify system launch
   configuration. Do not switch stores, move a selected home/store, copy selection
   records, or remove an unresolved attempt. Root inode/device bindings still
   reject replacement. Back up the external store as important application data.

An absent/unmounted, relative, aliased, nonprivate or otherwise invalid configured
store fails closed; there is **no fallback** to app-data for a bad explicit value.
If the variable is omitted, the existing default store is used; this cannot discover
an external selection and may still encounter the unchanged original blockers.
Set the same value again rather than deleting those blockers. Changing this
configuration is not a supported migration of a previous selection, and unresolved
attempts must be investigated in their original store.

This provides data-only fresh-home recovery for the legacy layout **only when**
both original leases and all existing empty-runtime/checkpoint requirements pass.
General non-empty-runtime crash recovery is still unsupported. Functional Rust/CLI
fixtures and mocked frontend tests are not packaged desktop/real IPC or relaunch
acceptance. Those gates remain pending.

## Retained-owner reconnect

For an acknowledged guarded retained-source rollback, native startup error is
cleared only after successful commit. The startup screen's **Recheck backend
connection** starts a new read-only readiness epoch and admits ordinary UI only
when native startup status is clear and health is `ok`/`degraded`. It never starts
or retries recovery, ignores old in-flight responses and cannot clear native
uncertainty. This does not grant offline recovery authority.
