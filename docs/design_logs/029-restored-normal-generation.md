# 029 — Separate restored normal-generation database (DRAFT integration seam)

`backup.restored_generation.materialize_generation(staged_home, transaction_id)`
now materializes an actual separate SQLite database from the exact prepared mapped
artifacts. This is a library-only offline native-transaction integration seam, not
an activation endpoint or usable restore flow. No ordinary Settings button or
production install gate is enabled.

## Custody and durability

The original canonical staged-home lease covers pending-record validation,
artifact/consent revalidation, copying and completion receipt. A second canonical
lease covers the new database's writes and receipt publication. The parent must
be canonical through the selected home, owned and private. An exclusive fsynced
parent staging reservation precedes mkdir, then an in-home staging blocker
precedes database publication. Both blockers deliberately remain even on success.
A failure or retry never adopts/deletes/overwrites partial or existing output.
An exclusive receipt binds transaction, original consent, new identity and final
DB hash only after transforms, integrity checks and final source revalidation.

The sibling name is derived from the prepared transaction UUID, not caller-chosen
paths. The instance remains bound to consent; the generation is new. Every
original staged artifact, including source/mapped DB, audit, review marker and
pending reservation remains byte-identical rollback material.

## Persisted interruption policy

Only the new offline copy is changed (the same private-offline SQLite exception
as staging; no live ConnectionFactory connection or migration):

- Nonterminal sessions become disconnected; every session loses host/tmux handles,
  alternate-screen and auto-accept flags. Terminal statuses/history are retained.
- Heartbeats become stopped and leaders stopped with no selected session.
- Unfinished legacy tasks become blocked/unassigned; unfinished graphs become
  error/unassigned, never todo/queued for automatic dispatch.
- Unfinished assignments become failed with interrupted delivery/startup truth,
  cleared active/accepted/verified flags and `restored_home_paused` reason.
- Running/requested provider helpers become cancelled; historical content stays.
- Restored DB configuration is removed from the new copy, and no source YAML is
  copied. The original staged configuration remains in the rollback artifacts.

Persistent no-auto-resume/runtime-disabled policy is in the reservation, blocker
and receipt. Today **all startup is refused** for this output; this is not proof
that an eventually enabled normal app's provider/reconnect/scheduler/front doors
honor the paused policy. No blocker-removal API or recovery instructions exist.

## Remaining gates

This is real database materialization, not live-source/native transaction custody.
It neither fences/drains the running source nor checkpoints/stops that process;
it does not transfer its lease, start a paused normal backend, attest readiness,
select a home, reroute desktop traffic, commit, abort or roll back. Those must use
the existing native ownership/transaction architecture and enforce policy before
any settings/resources/provider startup, including restart. Retained blockers
must not simply be removed to implement that path.

Ordinary Settings consent/cancel, persistent recovery/status, source/destination
continuous custody, authoritative writer closure/checkpoints, private exact-
generation readiness, atomic routing/ledger/selected-home publication, all fault
boundaries and genuine Quit/restart/second Quit remain required. PR378 combined
acceptance and independent PR396 behavioral execution also remain separate gates.
Signed fixture acceptance remains false and is not changed by these tests.
