"""App-resource closure only; never provider closure or home transfer authority."""

from __future__ import annotations

import os
import socket
import sqlite3
from typing import Any

from atc.core.maintenance import MaintenanceRefused


async def prepare(app: Any, gate: Any, transport: Any, *, leave_work_running: bool) -> str:
    lease = getattr(app.state, "home_lease", None)
    if (
        lease is None
        or lease.fd < 0
        or not callable(getattr(app.state, "maintenance_shutdown", None))
    ):
        raise MaintenanceRefused("managed_shutdown_unavailable")
    # Any marker, including corrupt files/symlinks, is unresolved. Never clear it.
    for name in ("maintenance-intent.json", "maintenance-intent.cleanup-pending"):
        if os.path.lexists(lease.home / ".atc" / name):
            raise MaintenanceRefused("maintenance_recovery_required")
    if getattr(app.state, "maintenance_handoff", None) is not None:
        raise MaintenanceRefused("handoff_already_pending")
    if getattr(app.state, "ordinary_quit_peer", None) is not None:
        raise MaintenanceRefused("quit_already_pending")
    if gate.inflight:
        return "busy"
    admissions = gate.admissions
    try:
        async with app.state.db.execute(
            "SELECT EXISTS(SELECT 1 FROM sessions), EXISTS(SELECT 1 FROM provider_helper_runs)"
        ) as cursor:
            row = await cursor.fetchone()
    except sqlite3.Error as error:
        raise MaintenanceRefused("retained_runtime_inventory_unavailable") from error
    if row is None:
        raise MaintenanceRefused("retained_runtime_inventory_unavailable")
    # An operation can start AND finish while SQLite yields, leaving a newly
    # created provider outside this snapshot. Require a retry in that case too.
    if gate.inflight or gate.admissions != admissions:
        return "busy"
    for name in ("maintenance-intent.json", "maintenance-intent.cleanup-pending"):
        if os.path.lexists(lease.home / ".atc" / name):
            raise MaintenanceRefused("maintenance_recovery_required")
    # Status/history never proves process exit. Explicit consent permits leaving
    # possible work alone, not stopping it or rewriting any persisted status.
    from atc.runtime.tmux.bootstrap import has_owned_bootstraps

    if (tuple(row) != (0, 0) or has_owned_bootstraps()) and not leave_work_running:
        return "choice_required"
    # No await between final admission check, fence and retained completion peer.
    peer = socket.socket(fileno=os.dup(transport.fileno()))
    gate.fence(gate.instance_id, gate.generation)
    app.state.ordinary_quit_peer = peer
    return "shutdown_requested"


def complete(app: Any) -> None:
    """Only own_app calls this after every original finalizer has succeeded."""
    peer = getattr(app.state, "ordinary_quit_peer", None)
    if peer is None:
        return
    try:
        if peer.send(b"Q") != 1:
            raise OSError("ordinary_quit_completion_failed")
    finally:
        peer.close()
