# 045 — Explicit external store for legacy fresh-source recovery

A legacy ATC source can be the entire OS user home. Application data beneath that
home cannot hold fresh recovery output without modifying the preserved original.
Do not weaken overlap checks, copy/delete the original, or manufacture runtime
exclusion from historical provider records.

`ATC_FRESH_RECOVERY_STORE` selects an operator-provisioned durable local directory
outside both original homes. The native selection-root function consumes it before
app-data lookup/creation. The same function is used by ordinary desktop startup,
explicit fresh preparation and separately consented relaunch. It validates an
existing absolute canonical user-owned private directory without creating it or
changing permissions. Invalid explicit configuration refuses instead of falling
back. No routing/discovery pointer is written into the original user home.

A validated fresh selection also scopes HOME to the new runtime home for its newly
spawned backend child, alongside ATC_HOME. Otherwise the unchanged universal
backend guard correctly sees the preserved OS-home cleanup marker and refuses.
No guard exemption is added: the original HOME still refuses, and ordinary native
launches plus the desktop anchor are unchanged. This separate config/provider home
namespace intentionally does not import filesystem credentials or agent settings.
It is not an OS sandbox or inherited authority over the original homes.

This is a new data-only recovery output layout, not migration of an existing
selection/store. The operator must preserve the exact launch environment on every
launch; Finder/login environment persistence is not installed here. Missing media
fails closed. Moving/copying a selection cannot satisfy existing home/store
inode/device bindings. Default app-data layout remains unchanged when no override
is supplied, and still refuses overlapping originals.

All worker and backend guards remain unchanged: exact IDs/consent, both established
exclusive original leases, checkpoint binding/integrity, zero sessions/helpers in
all three databases, durable no-replay attempt, exclusive selection, original
blocker retention and paused/no-auto-resume policy. Populated-runtime recovery,
real native IPC/relaunch and packaged acceptance remain separate unfinished gates.

Regression coverage includes read-only path validation/refusal and a simulated
whole-user-home source with nested Library/personal data, external output, original
byte preservation and durable startup resolution. Native regression runs in both
manifest entrypoints; explicit targeted Python/paused-permission tests and exact
import assertions are wired into established native-maintenance CI. A local
execution-layer denial is not a passing independent backend gate.
