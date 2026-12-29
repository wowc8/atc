"""Install process-local admission and the private owned desktop channel.

This is deliberately independent of home leasing: no shutdown, activation or DB
exclusivity is inferred from an idle admission report. Review apps never install it.
"""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi import FastAPI  # noqa: TC002 -- public lifecycle annotation

from atc.core import maintenance, owned_transport
from atc.runtime.quiescence import inspect_retained_runtime


def install(app: FastAPI) -> FastAPI:
    """Fence all normal runtime front doors with one exact-task-owned gate."""
    if hasattr(app.state, "maintenance"):
        raise RuntimeError("maintenance_already_installed")
    home = Path(os.environ.get("ATC_HOME", os.getcwd())).resolve()
    gate = maintenance.Admission(
        str(uuid5(NAMESPACE_URL, home.as_uri())),
        str(uuid4()),
        quiescence_check=inspect_retained_runtime,
    )
    app.state.maintenance = gate
    # Durable policy is independent of temporary replacement admission.
    from atc.backup.destination_activation import guard_selection

    app.state.agents_paused = False
    from atc.backup.fresh_recovery import paused_policy

    if paused_policy(home):
        app.state.agents_paused = True
    if os.path.lexists(home / ".atc/destination-selection.json"):
        guard_selection(home)
        app.state.agents_paused = True
    app.add_middleware(maintenance.AdmissionMiddleware, gate=gate)
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> Any:
        if maintenance.active is not None:
            raise RuntimeError("A normal runtime already owns process admission")
        maintenance.active = gate
        # Only a fully successful lifecycle proves orderly closure. Even if the
        # original context suppresses a failure, it must not release this owner.
        completed = False
        try:
            from atc.runtime.creation import creation_scope

            with creation_scope(gate.instance_id, gate.generation) as creations:
                app.state.runtime_creations = creations
                async with original(app):
                    channel = None
                    try:
                        channel = owned_transport.start(app, gate)
                        yield
                    finally:
                        gate.fence(gate.instance_id, gate.generation)
                        if channel is not None:
                            channel.cancel()
                            with suppress(asyncio.CancelledError):
                                await channel
                    completed = True
        finally:
            # Also covers resource entry failure/cancellation before its yield.
            # No await: fence this exact retained gate before failure escapes.
            gate.fence(gate.instance_id, gate.generation)
        if completed and maintenance.active is gate:
            maintenance.active = None

    app.router.lifespan_context = lifespan
    return app
