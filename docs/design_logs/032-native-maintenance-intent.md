# 032 — Native maintenance intent before fencing

## Decision

Extend the existing maintenance Backend/Lifecycle boundary with an initial intent
hook. Production NativeAdapter durably creates a fixed-size exclusive record in
the native runtime directory before fencing. Native startup refuses any unresolved
record before spawn. Do not add a second maintenance owner or claim checkpoint,
lease transfer or automatic crash recovery. Preserve fail-closed later stages.

## Consequences

An attempted transaction requires future explicit recovery even when no mutation
occurred. This intentionally prioritizes truthful uncertainty over automatic
restart. A journal alone is not universal exclusion: other supported starters,
canonical DB ownership, persistent backend identity, real artifact/DB checkpoints
and progress/recovery protocols must be reconciled before enabling maintenance.
See [contract and limitations](../native-maintenance-journal.md).
