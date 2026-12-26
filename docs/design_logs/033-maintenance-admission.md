# 033 — Backend maintenance admission and conservative drain

Depends on backend ownership PR369 (487a26a). This is an admission integration,
not updater installation or recovered-home activation.

The owned normal lifespan installs one process-local Admission before startup.
All RuntimeService role starts, workspace preparation, existing-row spawns,
instruction/task delivery, pending prompt submission and runtime restore are
fenced before provider resolution. Background orchestrators share that gate.
HTTP mutations and new WebSockets pass an ASGI admission guard; existing terminal
input is separately guarded. Already admitted operations are counted, not
cancelled. No pause, interrupt, stop, resume or unfence operation is introduced.
Existing sockets conservatively remain in-flight until disconnected.

Nested admission belongs only to the exact asyncio task holding an open logical
operation on the same gate. Nested runtime calls in an admitted HTTP/runtime
operation may finish after fencing and count once. New/detached tasks never
inherit admission (no ContextVar capability); they must independently enter and
are refused after fencing, even while their parent is still admitted. Exceptions
and cancellation release the outer ownership and counter in `finally`. Socket
lifetime admission is accounting only, not logical-operation ownership: later
messages on an existing socket must pass their own admission check.

The legacy mutating GET `/api/system/cleanup` (including its trailing-slash
alias) is explicitly guarded and counted before DB/filesystem cleanup. Read-only
HTTP verbs are not by themselves proof of read-only effects. The existing
`send_tower_message` boundary also holds authoritative admission across DB lookup,
status updates, pane inspection and actual key delivery; background notifications
cannot bypass it by calling outside RuntimeService. Provider mechanics are
unchanged.

## Trusted native adapter contract

The backend route contract accepts a configured secret capability of at least 32
characters via `ATC_MAINTENANCE_TOKEN`. Missing configuration returns 503;
invalid capability 403; stale `instance_id`/`generation` query values 409;
not-ready backend 503. Never pass capabilities through webview arguments,
URLs, logs or release metadata. A loopback address is NOT server authentication:
an unrelated local UID can occupy the port and return plausible success JSON.
Native bearer delivery/provisioning was therefore removed. Desktop startup
explicitly clears the inherited token; maintenance HTTP refuses before connect.
A trusted owned-child channel must be implemented before provisioning returns.
The adapter is unavailable; see [security checkpoint](../native-maintenance-adapter.md).
Shutdown/recovery/installation gates remain denied.

- POST `/api/maintenance/fence?instance_id=...&generation=...` installs a sticky
  generation fence, then returns a version-1 drain snapshot. Repeated calls for
  that exact owner are idempotent. Errors/unknown work do not clear the fence.
- GET `/api/maintenance/status` with the same identity/capability polls drain;
  before fence it returns 409. Responses are no-store and bind both identities.
- `work=active`: admitted mutation/runtime/socket or connecting/working DB row.
- `work=unknown`: missing/failed inventory, unrecognized/nonterminal row, or ANY
  remaining pane identity, including a DB-idle pane. No provider prompt parsing
  or optimistic session status is accepted as proof of quiescence.
- `work=idle`: no admitted operation and complete inventory contains only
  terminal rows without pane identities (including empty inventory).

Drain snapshots are not DB/process exit proofs and do not authorize mutation.
`agents_paused=false` and `activation_allowed=false` remain explicit. Readiness
adds fenced/paused facts but retains PR369's exact-instance/generation semantics.
The Python generation is a UUID; native owner-local u64 generations need an
explicit verified binding, never a cast or an equality assumption.

## Exact remaining production gates

1. Native Backend adapter capability provisioning/private loopback client,
   identity handshake, UUID/u64 generation mapping, bounded fence/status polling,
   refusal on active/unknown and explicit UI ownership of failure. Existing live
   sockets must close intentionally; no forced agent interruption is allowed.
2. Provider-neutral authoritative quiescence evidence for retained panes. Until
   then they are unknown, even when labeled idle; this intentionally refuses
   maintenance on a backend with retained runtime identities.
3. Await owned process-tree and ALL DB-user exit, then acquire/transfer PR369's
   canonical home lease before mutation. This process fence does not replace it.
4. Durable maintenance journal/crash blocker, restart-paused admission before
   startup reconciliation, generation-bound paused readiness and explicit finish.
   The current fence is process lifetime only; never restart as an unfence trick.
5. Checkpoint app payload+DB/schema, guarded signed install or approved REVIEW MODE
   activation, partial-start teardown and rollback. Persistent recovered runtime
   identity reset/review must never automatically resume restored agents.
6. Independent exact-head review, combined PR369/370 tests and real signed/native
   fixture acceptance before enabling updater or restore activation.

Tests use only synthetic DB inventory and disposable app/home fixtures; no
production lifespan, provider, live home, agent or restore is executed.
