"""Sticky process-generation admission fence; never interrupts or resumes agents.

Idle requires absence of live runtime identities, not optimistic DB idle labels.
A trusted native transport is deliberately not exposed as an unauthenticated API.
"""

from __future__ import annotations

import asyncio
from collections.abc import (  # noqa: TC003 -- decorator contract
    Awaitable,
    Callable,
    Coroutine,
    Iterator,
)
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
        self.admissions = 0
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
        self.admissions += 1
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
                from uuid import uuid4

                from atc.runtime.quiescence import (
                    QuiescenceEvidence,
                    QuiescenceRequest,
                    QuiescenceState,
                    RetainedRuntime,
                )

                loop = asyncio.get_running_loop()
                started = loop.time()
                deadline = started + 0.25
                request = QuiescenceRequest(
                    self.instance_id, self.generation, str(uuid4()), started, deadline
                )
                cursor = None
                try:
                    # Leave 50ms of the SAME absolute budget for cursor cleanup.
                    async with asyncio.timeout_at(deadline - 0.05):
                        cursor = await db.execute(
                            "SELECT status, id, provider, host, tmux_pane FROM sessions LIMIT 257"
                        )
                        rows = await cursor.fetchall()
                finally:
                    if cursor is not None:
                        async with asyncio.timeout_at(deadline):
                            await cursor.close()
                async with asyncio.timeout_at(deadline):
                    if any(row[0] in {"working", "connecting"} for row in rows):
                        work = "active"
                    elif len(rows) > 256:
                        work = "unknown"  # Never authorize a truncated inventory.
                    elif not rows:
                        work = "idle"
                    elif self.quiescence_check is not None:
                        expiries = []
                        for _, *fields in rows:
                            identity = RetainedRuntime(*fields)
                            if not identity.valid():
                                break
                            evidence = await self.quiescence_check(identity, request)
                            now = loop.time()
                            if not (
                                isinstance(evidence, QuiescenceEvidence)
                                and type(evidence.identity) is RetainedRuntime
                                and evidence.identity.valid()
                                and evidence.identity == identity
                                and evidence.request == request
                                and isinstance(evidence.state, QuiescenceState)
                                and type(evidence.observed_at) is float
                                and type(evidence.expires_at) is float
                                and started <= evidence.observed_at <= now
                                and now < evidence.expires_at <= deadline
                            ):
                                break
                            if evidence.state is QuiescenceState.ACTIVE:
                                work = "active"
                                break
                            if evidence.state is not QuiescenceState.QUIESCENT:
                                break
                            expiries.append(evidence.expires_at)
                        else:
                            # Early observations must still hold after later awaits.
                            if loop.time() < min(expiries):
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
) -> Callable[P, Coroutine[Any, Any, T]]:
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
            if scope["type"] == "websocket":
                # Account connection setup and each received frame, not the idle
                # socket lifetime. A dashboard socket otherwise prevents Quit
                # forever. Do not confer logical-operation ownership on input.
                from contextlib import ExitStack

                with ExitStack() as processing:
                    processing.enter_context(self.gate.enter(logical_operation=False))

                    async def admitted_receive() -> Any:
                        processing.close()
                        message = await receive()
                        processing.enter_context(self.gate.enter(logical_operation=False))
                        return message

                    await self.app(scope, admitted_receive, send)
            else:
                with self.gate.enter():
                    await self.app(scope, receive, send)
        except MaintenanceRefused:
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1013})
            else:
                from starlette.responses import JSONResponse

                await JSONResponse({"detail": "maintenance_admission_fenced"}, status_code=503)(
                    scope, receive, send
                )
