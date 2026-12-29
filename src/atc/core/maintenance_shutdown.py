"""Graceful owned-server exit with continuous canonical flock ownership."""

from __future__ import annotations

import array
import os
import socket
import sqlite3
from typing import Any

from atc.core.maintenance import MaintenanceRefused


async def require_empty_inventory(db: Any) -> None:
    """Establish only the empty case, never provider/process closure.

    One SQLite statement observes both retained identity tables in the same
    snapshot. Include orphaned helpers and terminal history: neither status nor
    a missing parent/PID grants closure authority. Missing tables also refuse.
    Populated shutdown needs a provider-owned cleanup capability, not a relaxed
    predicate here. This function must run under the existing admission fence.
    """
    try:
        async with db.execute(
            "SELECT EXISTS(SELECT 1 FROM sessions), EXISTS(SELECT 1 FROM provider_helper_runs)"
        ) as cursor:
            row = await cursor.fetchone()
    except sqlite3.Error as error:
        raise MaintenanceRefused("retained_runtime_inventory_unavailable") from error
    if row is None or tuple(row) != (0, 0):
        raise MaintenanceRefused("retained_runtime_shutdown_unavailable")


async def prepare(app: Any, gate: Any, transport: Any) -> dict[str, object]:
    """Shared native ordinary Quit/maintenance boundary; refusal keeps the fence.

    Helper-only legacy/corrupt inventories must also refuse until provider-owned
    cleanup exists. The native caller retains its intent on channel refusal.
    """
    callback = getattr(app.state, "maintenance_shutdown", None)
    lease = getattr(app.state, "home_lease", None)
    if callback is None or lease is None or lease.fd < 0:
        raise MaintenanceRefused("managed_shutdown_unavailable")
    status = await gate.drain(app.state.db)
    # Idle provider evidence is not process closure. Initial operational path is
    # strictly an authoritative EMPTY retained-runtime inventory.
    if status["work"] != "idle":
        raise MaintenanceRefused("retained_runtime_shutdown_unavailable")
    await require_empty_inventory(app.state.db)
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
