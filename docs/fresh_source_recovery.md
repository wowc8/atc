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

**Important limitation:** the desktop store is in application data beneath the user
home. It must be disjoint from BOTH preserved homes. A legacy source rooted at the
entire user home therefore refuses this path before worker attempt/output writes.
This does not solve that common legacy layout or general non-empty-runtime crash
recovery. The CLI's explicitly chosen disjoint output remains a separate procedure;
no alternate-store design or original-home unblock is implemented here. Functional
Rust/CLI fixtures and mocked frontend tests are not packaged desktop/real IPC or
relaunch acceptance. Those gates remain pending.

## Retained-owner reconnect

For an acknowledged guarded retained-source rollback, native startup error is
cleared only after successful commit. The startup screen's **Recheck backend
connection** starts a new read-only readiness epoch and admits ordinary UI only
when native startup status is clear and health is `ok`/`degraded`. It never starts
or retries recovery, ignores old in-flight responses and cannot clear native
uncertainty. This does not grant offline recovery authority.
