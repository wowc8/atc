# 034 — Real database checkpoint before refused native shutdown

The native adapter's stop stage now rechecks authoritative drain on the existing
owned channel. Only idle inventory requests `checkpoint_database` on that same
channel. The backend requires the exact live canonical-home lease and existing
admission generation, fences through the existing drain contract, resolves the
actual connected database, and rejects non-direct-home databases. Builtin provider
UNKNOWN still rejects retained runtime; an authoritative empty inventory succeeds.

A worker holds a separate SQLite BEGIN IMMEDIATE writer reservation throughout a
full SQLite backup, including unknown tables and committed WAL state. Existing
escaped writers holding a SQLite write transaction refuse before destination
creation. Destination creation is private/exclusive/no-follow, followed by SQLite
quick_check, file fsync and directory fsync. Existing/partial destinations are never
reused or repaired. Cancellation repeatedly shields the worker join, including
combined timeout/teardown cancellation, before channel teardown. The original
cancellation propagates only after the thread completes and releases its writer
reservation; a worker failure is consumed and retained as the cancellation cause.
Without caller cancellation, worker errors propagate normally.
SQLite progress gets a one-second cooperative budget, not a hard filesystem bound.
Trusted home directories and same-UID assumptions remain unchanged.

This is explicitly a DATABASE-ONLY ONLINE SNAPSHOT. It is not an old-payload
checkpoint, all-process exit proof, lease transfer or resumable recovery record.
The writer reservation ends after publication; an escaped idle connection can
write later. Therefore native stop STILL REFUSES after creating the snapshot,
never signals any process, never releases/transfers the home lease and never
permits mutation. All ordinary starters still honor the existing lease and native
intent marker without a new bypass. No new maintenance owner is introduced.

The standalone production-module Cargo test invokes native stop, real Python owned
transport, real canonical lease and real SQLite in a disposable child. Python
regressions separately cover full-table copying/no-clobber, escaped setsid writer
refusal and retained UNKNOWN refusal. This is not full native packaged acceptance.

## Unfinished requested operational transaction

Actual shutdown, race-free same-lease transfer to native/candidate, complete DB plus
old-payload checkpoint, persistent paused startup, exact-generation readiness,
rollback, finish and a trusted production install/restore Lifecycle caller remain
unimplemented. No full feature claim is supported by this draft. No signing,
release, merge, production restart or live provider interaction is authorized.
