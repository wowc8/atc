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
    response: dict[str, Any]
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
                if operation == "identity" and request["identity"] in (
                    None,
                    [gate.instance_id, gate.generation],
                ):
                    response = {"instance_id": gate.instance_id, "generation": gate.generation}
                else:
                    if request["identity"] != [gate.instance_id, gate.generation]:
                        return
                    if operation == "fence":
                        gate.fence(gate.instance_id, gate.generation)
                    elif operation not in {
                        "status",
                        "admission_state",
                        "checkpoint_database",
                        "shutdown",
                        "replacement_ready",
                        "replacement_activate",
                        "destination_activate",
                        "ordinary_quit",
                        "ordinary_quit_leave_work_running",
                    }:
                        return
                    if operation in {"ordinary_quit", "ordinary_quit_leave_work_running"}:
                        from atc.core.ordinary_quit import prepare as prepare_quit

                        try:
                            outcome = await prepare_quit(
                                app,
                                gate,
                                writer.get_extra_info("socket"),
                                leave_work_running=operation == "ordinary_quit_leave_work_running",
                            )
                        except MaintenanceRefused as error:
                            outcome = str(error)
                        response = {
                            "protocol_version": 1,
                            "instance_id": gate.instance_id,
                            "generation": gate.generation,
                            "ordinary_quit": outcome,
                        }
                    elif operation == "admission_state":
                        response = {"admission_fenced": gate.fenced}
                    elif operation == "destination_activate":
                        from atc.backup.destination_activation import activate

                        status = await gate.drain(getattr(app.state, "db", None))
                        if status["work"] != "idle":
                            raise MaintenanceRefused("destination_not_ready")
                        response = activate(app, owner)
                    elif operation in {"replacement_ready", "replacement_activate"}:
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
                            signed = (
                                commit.get("phase") == f"normal_handoff_committed_{owner}"
                                and intent.get("purpose") == "signed_update"
                                and owner
                                in (
                                    intent.get("candidate_generation"),
                                    intent.get("rollback_generation"),
                                )
                            )
                            restored = False
                            if intent.get("purpose") == "restore_activation":
                                receipt = json.loads(
                                    (
                                        lease.home / ".atc/restored-source-rollback-commit.json"
                                    ).read_bytes()
                                )
                                checkpoint = json.loads(
                                    (
                                        lease.home / ".atc/restored-source-checkpoint.json"
                                    ).read_bytes()
                                )
                                old = intent.get("current_generation")
                                restored = (
                                    type(old) is int
                                    and type(intent.get("rollback_generation")) is int
                                    and type(intent.get("candidate_generation")) is int
                                    and owner == old + 2 == intent["rollback_generation"]
                                    and intent["candidate_generation"] == old + 1
                                    and commit.get("phase")
                                    == f"restore_source_handoff_committed_{owner}"
                                    and receipt.get("state") == "source_rollback_committed"
                                    and receipt.get("identity")
                                    == [gate.instance_id, gate.generation]
                                    and type(receipt.get("native_generation")) is int
                                    and type(receipt.get("source_generation")) is int
                                    and type(checkpoint.get("source_generation")) is int
                                    and receipt.get("native_generation") == owner
                                    and receipt.get("source_generation") == old
                                    and receipt.get("agents_paused") is True
                                    and receipt.get("auto_resume") is False
                                    and checkpoint.get("state") == "source_checkpointed"
                                    and checkpoint.get("source_generation") == old
                                    and all(
                                        receipt.get(key) == checkpoint.get(key)
                                        and receipt.get(key) is not None
                                        for key in ("operation_id", "transaction_id", "destination")
                                    )
                                )
                            if not (signed or restored):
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
                if response.get("ordinary_quit") == "shutdown_requested":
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
