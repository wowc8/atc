"""Owned desktop AF_UNIX channel; no HTTP capability or caller text reflection.

The shell exclusively creates the 0700 rendezvous directory before spawn.
Same-UID processes are trusted, as with the local home lease. Never reconnect
or adopt a replacement endpoint after channel loss.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
from contextlib import suppress
from typing import Any

from atc.core.maintenance import Admission, MaintenanceRefused


async def serve(path: str, owner: int, gate: Admission, app: Any) -> None:
    writer = None
    try:
        info = os.stat(os.path.dirname(path), follow_symlinks=False)
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700
        ):
            return
        reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(path, limit=1024), 2)
        while True:
            # Idle time is allowed; every actual frame and operation is bounded.
            first = await reader.read(1)
            if not first:
                return
            async with asyncio.timeout(2):
                line = first + await reader.readline()
                if len(line) > 1024 or not line.endswith(b"\n"):
                    return
                request = json.loads(line)
                if not isinstance(request, dict) or set(request) != {
                    "protocol_version",
                    "owner",
                    "operation",
                    "identity",
                }:
                    return
                if (
                    type(request["owner"]) is not int
                    or request["owner"] != owner
                    or type(request["protocol_version"]) is not int
                    or request["protocol_version"] != 1
                ):
                    return
                operation = request["operation"]
                if operation == "identity" and request["identity"] is None:
                    response = {"instance_id": gate.instance_id, "generation": gate.generation}
                else:
                    if request["identity"] != [gate.instance_id, gate.generation]:
                        return
                    if operation == "fence":
                        gate.fence(gate.instance_id, gate.generation)
                    elif operation not in {
                        "status",
                        "checkpoint_database",
                        "shutdown",
                        "replacement_ready",
                        "replacement_activate",
                    }:
                        return
                    if operation in {"replacement_ready", "replacement_activate"}:
                        lease = app.state.home_lease
                        status = await gate.drain(getattr(app.state, "db", None))
                        if (
                            not getattr(app.state, "replacement_pending", False)
                            or not lease.ready
                            or status["work"] != "idle"
                        ):
                            raise MaintenanceRefused("replacement_not_ready")
                        response = {
                            "ready": True,
                            "mode": "normal",
                            "native_generation": owner,
                            "admission_fenced": True,
                            "agents_paused": True,
                        }
                        if operation == "replacement_activate":
                            # A crash at any earlier boundary keeps the intent and
                            # admission fence. Native commits ownership before this receipt.
                            commit = json.loads(
                                (lease.home / ".atc/transaction-state.json").read_bytes()
                            )
                            intent = json.loads(
                                (lease.home / ".atc/maintenance-intent.json").read_bytes()
                            )
                            if (
                                commit.get("phase") != f"normal_handoff_committed_{owner}"
                                or intent.get("purpose") != "signed_update"
                                or owner not in (
                                    intent.get("candidate_generation"),
                                    intent.get("rollback_generation"),
                                )
                            ):
                                raise MaintenanceRefused("replacement_commit_missing")
                            gate.fenced = False
                            app.state.replacement_pending = False
                            response = {"activated": True}
                    elif operation == "shutdown":
                        from atc.core.maintenance_shutdown import prepare

                        response = await prepare(app, gate, writer.get_extra_info("socket"))
                    elif operation == "checkpoint_database":
                        from atc.core.maintenance_checkpoint import checkpoint

                        response = await checkpoint(app, gate)
                    else:
                        response = await gate.drain(getattr(app.state, "db", None))
                payload = json.dumps(response, separators=(",", ":")).encode() + b"\n"
                if len(payload) > 16384:
                    return
                writer.write(payload)
                await writer.drain()
                if operation == "shutdown":
                    app.state.maintenance_shutdown()
                    return
    except (OSError, ValueError, TimeoutError, MaintenanceRefused):
        # Static, silent failure; never log supplied frame/path/secret bytes.
        return
    finally:
        if writer is not None:
            writer.close()
            with suppress(OSError):
                await writer.wait_closed()


def start(app: Any, gate: Admission) -> asyncio.Task[None] | None:
    path = os.environ.get("ATC_MAINTENANCE_SOCKET")
    owner = os.environ.get("ATC_MAINTENANCE_OWNER", "")
    if not path:
        return None
    if not owner.isascii() or not owner.isdecimal() or not 0 < int(owner) < 2**64:
        raise ValueError("maintenance_owner_invalid")
    return asyncio.create_task(serve(path, int(owner), gate, app))
