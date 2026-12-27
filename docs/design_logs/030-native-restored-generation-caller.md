# 030 — Native caller for offline restored-generation materialization

The production desktop now registers `recovery_generation_materialize(operation,
transaction, confirmed)`. This calls the existing native adapter, authenticates its
owned source channel, checks unresolved source intent, and derives the staged
home from the exact Settings operation UUID. Neither caller paths, executable
paths, command arguments nor runtime-enable flags are accepted from the webview.
An open restricted review must be closed first. Review, materialization, updater
and Quit serialize through the established native state locks.

The existing native-selected normal sidecar executable dispatches
`--maintenance-generation-worker` before importing normal application startup.
A private inherited Unix socket carries the bounded durable receipt. The native
parent caps transport/exit at one 30-second deadline and receipt size at 64 KiB,
checks transaction, derived home and paused/no-runtime/no-auto-resume claims,
waits the exact child and observes process-group absence. Cleanup reuses native
`OwnedChild` custody and only the remaining absolute budget: no blocking wait or
fresh cleanup timeout. Any unresolved group/wait/signal failure retains the owner
in `NativeAdapter`, refusing later owned-channel lifecycle work, Quit and retries.
A reaped leader permanently revokes signal authority even if descendants survive;
such groups remain fail-closed, not killed using a recycled numeric identity.
Adapter destruction retains unresolved anchors without a destructor wait. Recovery
of that retained state is deliberately not an automatic retry/activation surface.
Timeout/error never removes persistent generation/source blockers or adopts
existing partial output.
The worker acquires the existing staged/new-home leases; no live-source lease is
released or transferred. The actual SQLite generation transform is PR397's
existing implementation, not a second copy.

This is a real production native-to-frozen-dispatch materialization integration,
**not usable normal restored-home activation**. It does not fence/drain/stop a
running source, checkpoint its live writers, start a normal candidate, select a
home, transfer desktop ledger/router ownership, commit activation or roll back
one. It never removes startup blockers. Source runtime and key provisioning stay
untouched. There is intentionally no Settings activation button advertising this
as complete, nor any automatic agent resume. The native IPC returns a truthfully
`generation_materialized`/`runtime_enabled=false` receipt, not `activated`.

Acceptance separately covers worker unit failures, real selected Python sidecar
dispatch with a disposable real database, and the production Rust runner through
the real dispatcher and SQLite materializer. These are source/disposable tests,
not installed/frozen app or live restore acceptance. Full activation and ordinary
Settings acceptance remain implementation work, not external authorization gates.
