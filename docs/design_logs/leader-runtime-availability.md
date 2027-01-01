# Leader runtime availability after paused recovery

## Decision
Keep durable workflow history separate from current runtime availability. Recovery
pauses reconnect and cleanup intentionally; it must not leave planning/managing
rows presented as live. The manager read API performs bounded provider inspection
and projects status without mutating records. Explicit Start must perform the same
check before reusing an apparently active session. Unknown inspection or an
unowned Codex pane refuses replacement rather than claiming exit or adopting it.

Missing bindings mean unavailable to this backend, not historical process exit.
No PID probing, process killing, marker removal, database repair, or agent replay
is introduced. PTY reader presence is not treated as provider liveness.

The console must suppress its existing idle auto-start effect for paused agents
and historical active Leaders projected unavailable. Start remains an explicit
operator action. Kickoff payloads and acknowledgment semantics are untouched.

## Validation and remaining acceptance
Disposable in-memory DB tests cover paused recovery, live Leader, normal restart,
inspection errors, unowned pane identity, and explicit Start reuse/replacement
boundaries. UI tests verify Start/no Stop/no automatic POST in recovery states.
Native packaged acceptance remains: on a disposable recovery fixture relaunch,
verify Start with no live Codex, no auto-resume, explicit Start creates one live
Leader, subsequent refresh/relaunch behavior, and live Leader is not disrupted.
Do not reboot or launch against the working user's home to collect acceptance.

## Ace extension and Leader review
Ace lists had the same direct historical-status projection. Shared provider-bound
availability now drives their projected status and controls without DB repair.
Ace Start differs from Leader Start: it only delivers to an existing runtime.
Unavailable/unknown Ace bindings therefore require inspect/recover, not an implicit
respawn; manual Start rechecks immediately before writing working state. List
inspection is bounded to eight concurrent requests with no transient UI state.
Leader review also closed status/provider-switch bypasses: inspect every linked
row, preserve its history, and refuse a live previous-provider replacement.

Regression evidence: 82 focused backend tests, 36 frontend tests, TypeScript build,
and touched-Python Ruff checks pass. Broader probes found seven existing failures
(six Leader API progress-mock expectations, one deployed-file cleanup expectation),
all reproduced against archived 32bed28. These are not live/native acceptance.
Remaining disposable native checks include paused cold startup with stale/live Aces,
unknown provider binding, explicit live-Ace Start, refusal of unavailable/unknown
Start without duplicate spawn, and stable controls across refresh. No application
launch, reboot, or production-home/runtime inspection was performed.
