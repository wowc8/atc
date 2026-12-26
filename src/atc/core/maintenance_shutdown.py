"""Graceful owned-server exit with continuous canonical flock ownership."""

from __future__ import annotations

import array
import os
import socket
from typing import Any

from atc.core.maintenance import MaintenanceRefused


async def prepare(app: Any, gate: Any, transport: Any) -> dict[str, object]:
    callback = getattr(app.state, "maintenance_shutdown", None)
    lease = getattr(app.state, "home_lease", None)
    if callback is None or lease is None or lease.fd < 0:
        raise MaintenanceRefused("managed_shutdown_unavailable")
    status = await gate.drain(app.state.db)
    # Idle provider evidence is not process closure. Initial operational path is
    # strictly an authoritative EMPTY retained-runtime inventory.
    async with app.state.db.execute("SELECT COUNT(*) FROM sessions") as cursor:
        row = await cursor.fetchone()
    if status["work"] != "idle" or row is None or row[0] != 0:
        raise MaintenanceRefused("retained_runtime_shutdown_unavailable")
    if not (lease.home / ".atc" / f"database-checkpoint-{lease.generation}.sqlite3").is_file():
        raise MaintenanceRefused("database_checkpoint_required")
    if not (lease.home / ".atc" / "maintenance-intent.json").is_file():
        raise MaintenanceRefused("maintenance_intent_required")
    if getattr(app.state, "maintenance_handoff", None) is not None:
        raise MaintenanceRefused("handoff_already_pending")
    app.state.maintenance_handoff = socket.socket(fileno=os.dup(transport.fileno()))
    info = os.fstat(lease.fd)
    return {
        **status,
        "shutdown_requested": True,
        "canonical_home": str(lease.home),
        "lock_device": info.st_dev,
        "lock_inode": info.st_ino,
    }


def complete(app: Any, lease: Any) -> None:
    """Called ONLY after all original resource finalizers successfully return.

    SCM_RIGHTS duplicates the same open file description: never LOCK_UN and never
    unlink/reopen the lock. Even a queued descriptor retains flock on sender exit.
    """
    peer = getattr(app.state, "maintenance_handoff", None)
    if peer is None:
        return
    try:
        if (
            peer.sendmsg(
                [b"L"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [lease.fd]))]
            )
            != 1
        ):
            raise OSError("lease_handoff_incomplete")
    finally:
        peer.close()


def run(app: Any, **kwargs: Any) -> None:
    """Supported owned server runner; shutdown is Uvicorn's awaited lifespan."""
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app, **kwargs))
    app.state.maintenance_shutdown = lambda: setattr(server, "should_exit", True)
    server.run()
