# Native owned-group exit prerequisite

## Implemented boundary

The existing `OwnedBackend<CommandChild>` now retains an `OwnedProcessGroup`
observation handle alongside the exact native generation. Desktop startup captures
it from the actual shell-plugin spawn result (with `set_process_group(true)`), not
from readiness HTTP, a webview PID, process-name discovery or a substitute listener.
Capture requires `getpgid(child_pid) == child_pid`, a positive representable PID,
and a group different from the desktop's own group. Failure retains ordinary
child cleanup ownership but leaves the maintenance prerequisite unavailable.

`verify_group_exit_prerequisite(generation, budget)` uses `kill(-pgid, 0)` to check
**all members of that process group**, not just the bootloader/direct child.
Only ESRCH succeeds. EPERM and other query failures refuse. One monotonic deadline
covers the complete poll; caller budgets are capped at five seconds, with at most
10ms between observations. Zero budget performs one observation without sleeping.
This is blocking code for a native blocking worker, never the UI/event loop.
Scheduling/syscall stalls are not hard real-time bounded by this polling budget.

Success does not remove the child handle, release the generation reservation,
unfence input, grant a lease, restart anything, install anything or activate data.
No termination signal is sent by this observer. Ordinary app-exit cleanup is
unchanged and does NOT call this observer or claim successful group/tree exit.
The existing native stop/lease/checkpoint/restart/rollback refusals remain intact.

## Exact technical prerequisites before DB-lease handoff

1. Independently approve and integrate universal canonical DB/home ownership
   (separately owned PR369), reconciling with main's existing admission owner.
   The native adapter currently has no lock pathname/protocol/descriptor transfer
   bound to the backend's canonical DB identity. Do not add a second unrelated
   lock or interpret this process-local ledger as a database lease.
2. Provide an authoritative shutdown/closure path after proven retained-runtime
   quiescence and independent-input exclusion. PR374 is not imported here; current
   built-in providers do not establish that exclusion. Do not invoke shutdown
   merely because a direct child exits or an HTTP status reports idle.
3. Account for DB users outside the captured group, including processes that
   call `setsid`/`setpgid`, preexisting tmux/provider servers and other starters.
   POSIX process groups are not process-tree containment. Group absence cannot
   prove escaped descendants or every DB user exited. The universal ownership
   protocol must exclude these supported writers before mutation.
4. Acquire/retain the same universal lease nonblockingly after group absence,
   bind it to canonical DB/home and exact old/new generation, and define crash-safe
   descriptor/access handoff to the selected paused candidate. Group observations
   are instant facts, not durable capabilities: a reused numeric PGID can block
   conservatively and is never a safe later signal target. This change sends none.
5. Persist checkpoint/journal, paused exact-generation startup/readiness and
   guarded rollback before any install or restore activation can be enabled.

There is intentionally **no placeholder successful lease acquisition** and no
claim that this slice completes `Backend::stop_owned`'s stronger tree/DB contract.
The new production-connected group observation is a necessary prerequisite only;
its execution is not automatically invoked by any maintenance transaction yet.

## Regression coverage

The serde-only native contract crate compiles the actual production observer and
owner. Disposable POSIX children prove that a surviving same-group descendant
blocks after its direct parent is reaped, then absence succeeds after it exits.
Other cases cover wrong generation, missing group, invalid/self IDs, bounded live
group timeout, retained reservation after success and continued lease refusal.
No provider, production backend, DB, network service or agent is started by these
new tests. Full Tauri compilation and packaged-sidecar acceptance are separate
unexecuted gates. Existing CI already includes this crate on macOS.
