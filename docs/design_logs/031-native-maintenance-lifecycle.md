# 031 — Native maintenance transaction and owned sidecar generations

## Status and scope

Implemented protocol and native sidecar ownership bookkeeping; **not enabled
installation or restore activation**. The production drain/lease adapter remains
unavailable. No live process was restarted and no signing material was accessed.

## Decision

`src-tauri/src/maintenance.rs` owns a single-use native transaction, shared by
signed update and future restore activation. It orders:

1. Fence authoritative backend admission, then inspect/drain work. Active or
   unknown work blocks before shutdown or mutation.
2. Stop and await the exact owned generation, acquire an interprocess home lease,
   and create a durable compatible rollback checkpoint before invoking mutation.
3. Start the next generation **paused**, then require that exact generation's
   readiness, fenced admission and paused agents. Restore additionally requires
   persistent recovery review mode.
4. Hand ownership to the verified generation without resuming work. A failed
   handoff blocks; it must not trigger writes after potentially losing the lease.
5. On mutation/start/readiness failure, stop even a partially started candidate
   before rollback writes, then start a different fresh paused generation and
   verify it before reporting recovered. Failed rollback stays blocked. Panics do
   not automatically release fences, resume agents, or make a transaction reusable.

These are trusted adapter obligations, not webview booleans. There is no production
`Backend` adapter yet. `Unavailable` rejects at the first fence and never invokes
mutation. The coordinator is not exposed as install IPC, and the updater's existing
mandatory-signature configuration and check-only capability remain unchanged.

The actual desktop sidecar uses `OwnedBackend<CommandChild>`: reserve a monotonic
in-owner generation before spawn, reject duplicate/replaced handles, cancel failed
spawn reservations without reusing identities, and generation-check process events.
An old receiver cannot clear or set the startup error for a newer child. Normal app
exit only takes/kills its owned handle. These are **not** guarantees that killing
waited for process-tree/DB exit, that another desktop cannot start, or that the
backend is ready. An ordinary process termination event does not prove all workers
have exited. This slice does not add a new restart path.

## Required activation follow-up

- Implement the backend adapter's deadline-bound authoritative admission fencing,
  complete active-work accounting (including independent agents), safe drain,
  awaited owned process-tree/DB shutdown, and universal cross-process startup/home
  lease. Do not use generic health or a frontend session count as proof.
- Bind readiness to persistent home/instance identity plus fresh generation; the
  current generation counter is deliberately owner-local, not restart-persistent.
- Implement durable checkpoint/journal and crash recovery for app payload plus DB
  schema compatibility; verify rollback cannot mutate while a candidate owns DB.
- Implement an actual paused backend start and persistent restored-home REVIEW MODE;
  never implicitly resume restored sessions. Coordinate with the separate restore
  staging owner rather than changing that worktree or bypassing startup blockers.
- Obtain authorized dedicated updater-key custody/provisioning; public key only in
  config, CI private secret only in the signing step. Publish validated native
  payloads/signatures and immutable HTTPS stable/prerelease manifests. Preserve
  plugin signature verification and Apple trust checks. No fake/default key.
- Add explicit user confirmation, cancellable download/install state, reviewed
  native install IPC only after the above gates, and disposable signed native
  upgrade/rollback/crash tests on both supported Mac targets.

## Validation boundary

The dependency-free Rust suite tests ordering, active/unknown blockers, every
pre-mutation failure, stale readiness, rollback/partial-start failure, paused review
requirements, single-use/panic behavior, overflow, and owned/stale process handles.
Release-contract CI runs these on Linux and macOS, plus formatting and existing
fail-closed packaging contracts. Full native-library tests are run locally with
`TAURI_CONFIG='{"bundle":{"externalBin":[]}}'` solely to omit an unbuilt sidecar.
This is not packaging, real-backend drain, cryptographic signature, or installed
update acceptance. Mocked Backend tests cannot prove the missing adapter's claims.
