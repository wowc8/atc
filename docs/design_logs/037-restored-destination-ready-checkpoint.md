# 037 — Durable paused destination readiness checkpoint (partial activation delivery)

The existing `prepare_restored_candidate` continuation now exclusively persists
`restored-destination-ready.json` in the SOURCE transaction metadata, then syncs
`restore_destination_ready_paused_<generation>` through the existing phase writer.
This occurs only after the selected private normal factory's exact-generation,
fenced/paused readiness and identity checks. The record binds operation,
transaction, old+1 native generation, destination receipt and private identity.
It explicitly denies selection, activation, replay and automatic agent resume.

An existing/partial receipt refuses preparation before destination acquisition or
spawn. Write/phase uncertainty does not consume or drop the retained destination
adapter, child/group/channel or source/destination lease. It leaves the source
checkpoint and original startup blockers untouched. This is diagnostic/durable
transaction evidence, NOT authority to reconstruct lost custody after a crash.
Explicit abort/source rollback continue through the existing retained owner;
this readiness record does not authorize either action on its own.

## Deliberately not completed

This is a bounded checkpoint toward activation, not destination activation commit.
The source transaction's destination adapter still owns a nested replacement;
no destination child/channel is transferred to the desktop ledger. Native startup
still derives its runtime home directly from the user's home, not a durable selected
home record. The private activation peer accepts signed replacement or explicit
SOURCE rollback, not destination restore activation. Generation/staging blockers
remain. Ordinary Settings still does not invoke the complete activation transaction.

A correct next change must integrate those together: prove retained source exit,
revalidate both leases and exact candidate readiness/transaction, transfer the exact
destination child/group/channel into the existing desktop ledger, commit a durable
selected-home record with a crash-time resolver that refuses ambiguity, and bind
the private destination acknowledgement to that commit before guarded completion
of BOTH roots' blockers. Preserve checkpoint/history and source rollback authority;
never infer custody from this receipt, delete markers to manufacture success,
automatically resume agents or overwrite the source home. Post-transfer failures
must retain the actual destination authority, not report the old source as owner.
Lost activation acknowledgements must not be described as proof admission stayed
fenced. These integration requirements are unfinished implementation, not an
external authorization blocker.

## Validation scope

Pure Rust production-module probes cover exact/mismatched readiness bindings,
boolean/stale generations, home/identity/policy changes, exclusive mode0600 receipt
persistence, uncertain phase collision and retained evidence, and existing prepare
refusal before spawn. Existing source and rollback-history guards run separately.
No successful live normal-destination activation, installed Settings flow or
physical crash/power-loss recovery is claimed by these tests.
