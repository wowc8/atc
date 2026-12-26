"""Sticky process-generation admission fence; never interrupts or resumes agents.

Idle requires absence of live runtime identities, not optimistic DB idle labels.
A trusted native transport is deliberately not exposed as an unauthenticated API.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterator  # noqa: TC003 -- decorator contract
from contextlib import contextmanager
from functools import wraps
from typing import Any, ParamSpec, TypeVar

P = ParamSpec("P")
T = TypeVar("T")


class MaintenanceRefused(RuntimeError):  # noqa: N818 -- stable refusal contract
    """Stale owner or admission refused by maintenance."""


class Admission:
    def __init__(self, instance_id: str, generation: str, *, quiescence_check: Any = None) -> None:
        self.quiescence_check = quiescence_check
        self.instance_id = instance_id
        self.generation = generation
        self.fenced = False
        self.inflight = 0
        # Task identity, not inherited ContextVars: detached work must re-admit.
        self._owners: set[asyncio.Task[Any] | None] = set()

    def fence(self, instance_id: str, generation: str) -> None:
        if (instance_id, generation) != (self.instance_id, self.generation):
            raise MaintenanceRefused("maintenance_generation_mismatch")
        self.fenced = True

    @contextmanager
    def enter(self, *, logical_operation: bool = True) -> Iterator[None]:
        # No await between check and increment; same backend event loop only.
        try:
            owner = asyncio.current_task()
        except RuntimeError:  # Synchronous callers have no running event loop.
            owner = None
        if logical_operation and owner in self._owners:
            yield
            return
        if self.fenced:
            raise MaintenanceRefused("maintenance_admission_fenced")
        self.inflight += 1
        if logical_operation:
            self._owners.add(owner)
        try:
            yield
        finally:
            if logical_operation:
                self._owners.remove(owner)
            self.inflight -= 1

    async def drain(self, db: Any) -> dict[str, object]:
        if not self.fenced:
            raise MaintenanceRefused("maintenance_fence_required")
        work = "unknown"
        if self.inflight:
            work = "active"
        elif db is not None:
            try:
                cursor = await db.execute("SELECT status, tmux_pane FROM sessions")
                try:
                    rows = await cursor.fetchall()
                finally:
                    await cursor.close()
                if any(status in {"working", "connecting"} for status, _ in rows):
                    work = "active"
                elif not rows:
                    work = "idle"
                # Idle labels/pane absence are not authoritative runtime proof.
                if work == "unknown" and self.quiescence_check is not None:
                    from atc.runtime.quiescence import (
                        QuiescenceEvidence,
                        QuiescenceState,
                        RetainedRuntime,
                    )

                    # One absolute budget and a capped complete inventory. No
                    # per-agent timeout multiplication or persistent evidence cache.
                    async with asyncio.timeout(0.25):
                        cursor = await db.execute(
                            "SELECT id, provider, host, tmux_pane FROM sessions LIMIT 257"
                        )
                        try:
                            identities = await cursor.fetchall()
                        finally:
                            await cursor.close()
                        if len(identities) <= 256:
                            states = []
                            for row in identities:
                                identity = RetainedRuntime(*row)
                                evidence = await self.quiescence_check(identity)
                                state = QuiescenceState.UNKNOWN
                                if (
                                    isinstance(evidence, QuiescenceEvidence)
                                    and evidence.identity == identity
                                    and isinstance(evidence.state, QuiescenceState)
                                ):
                                    state = evidence.state
                                states.append(state)
                                if state is QuiescenceState.ACTIVE:
                                    work = "active"
                                    break
                            else:
                                if states and all(
                                    state is QuiescenceState.QUIESCENT for state in states
                                ):
                                    work = "idle"
            except Exception:
                work = "unknown"
        # An admitted operation cannot be overlooked across the DB await.
        if self.inflight:
            work = "active"
        return {
            "protocol_version": 1,
            "instance_id": self.instance_id,
            "generation": self.generation,
            "admission_fenced": self.fenced,
            "inflight": self.inflight,
            "work": work,
            "agents_paused": False,
            "activation_allowed": False,
        }


# Only the owned normal server lifespan installs this. Separate RuntimeService
# instances and background orchestrators share the same authoritative fence.
active: Admission | None = None


def runtime_admission(  # noqa: UP047 -- retain conventional ParamSpec typing
    function: Callable[P, Awaitable[T]],
) -> Callable[P, Awaitable[T]]:
    @wraps(function)
    async def guarded(*args: P.args, **kwargs: P.kwargs) -> T:
        gate = active
        if gate is None:
            return await function(*args, **kwargs)
        with gate.enter():
            return await function(*args, **kwargs)

    return guarded


class AdmissionMiddleware:
    """Fence HTTP mutations and new sockets, including existing HTTP operations."""

    def __init__(self, app: Any, gate: Admission) -> None:
        self.app = app
        self.gate = gate

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        mutation = scope["type"] == "websocket" or (
            scope["type"] == "http"
            and (
                scope["method"] not in {"GET", "HEAD", "OPTIONS"}
                # Legacy GET performs DB deletion and filesystem cleanup.
                or scope.get("path", "").rstrip("/") == "/api/system/cleanup"
            )
        )
        if scope.get("path") == "/api/maintenance/fence" and scope["type"] == "http":
            mutation = False  # separately authenticated and generation-bound
        if not mutation:
            await self.app(scope, receive, send)
            return
        try:
            # Socket lifetime is accounting only, never ownership for later input.
            with self.gate.enter(logical_operation=scope["type"] != "websocket"):
                await self.app(scope, receive, send)
        except MaintenanceRefused:
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1013})
            else:
                from starlette.responses import JSONResponse

                await JSONResponse({"detail": "maintenance_admission_fenced"}, status_code=503)(
                    scope, receive, send
                )
