"""Local POSIX backend ownership. Lock files must never be unlinked while in use."""

from __future__ import annotations

import fcntl
import os
import stat
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi import FastAPI, Request  # noqa: TC002 -- endpoint annotation runtime resolution
from fastapi.responses import JSONResponse


class HomeLease:
    """Nonblocking, kernel-released lease over a canonical existing backend home."""

    def __init__(self, home: Path) -> None:
        self.home = home.resolve(strict=True)
        if not self.home.is_dir():
            raise ValueError("Backend home must be a directory")
        # Outside the home: review homes remain byte-for-byte unchanged.
        path = self.home.parent / (".atc-backend-" + self.home.name + ".lock")
        self.fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(self.fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("Invalid backend ownership lock")
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            os.close(self.fd)
            raise
        self.generation = str(uuid4())
        self.instance_id = str(uuid5(NAMESPACE_URL, self.home.as_uri()))
        self.ready = False

    def close(self) -> None:
        self.ready = False
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1


def own_app(app: FastAPI, lease: HomeLease, *, mode: str) -> FastAPI:
    """Release only after successful orderly resource shutdown; failures fail closed.

    Startup/teardown failures retain the lease until process exit because existing
    resources may still own DB handles. Never infer shutdown from a failed health check.
    """
    from atc.core import maintenance

    original = app.router.lifespan_context
    gate = maintenance.Admission(lease.instance_id, lease.generation)
    if mode == "normal":
        app.add_middleware(maintenance.AdmissionMiddleware, gate=gate)
        app.state.maintenance = gate

    @asynccontextmanager
    async def owned_lifespan(app: FastAPI) -> Any:
        if mode == "normal":
            if maintenance.active is not None:
                raise RuntimeError("A normal runtime already owns process admission")
            maintenance.active = gate
        try:
            async with original(app):
                import asyncio
                from contextlib import suppress

                from atc.core import owned_transport

                channel = owned_transport.start(app, gate) if mode == "normal" else None
                lease.ready = True
                try:
                    yield
                finally:
                    lease.ready = False
                    if channel is not None:
                        channel.cancel()
                        with suppress(asyncio.CancelledError):
                            await channel
        except ValueError:
            # Review validation closes its read-only connection before raising.
            # Cancellation and arbitrary runtime failures still retain ownership.
            if mode == "review":
                lease.close()
            raise
        if maintenance.active is gate:
            maintenance.active = None
        lease.close()

    app.router.lifespan_context = owned_lifespan
    app.state.home_lease = lease

    if mode == "normal":
        import secrets

        capability = os.environ.get("ATC_MAINTENANCE_TOKEN", "")

        def authorize(request: Request) -> None:
            from fastapi import HTTPException

            if len(capability) < 32:
                raise HTTPException(503, "maintenance_owner_unconfigured")
            if not secrets.compare_digest(
                request.headers.get("Authorization", ""), "Bearer " + capability
            ):
                raise HTTPException(403, "maintenance_owner_required")
            if not lease.ready or lease.fd < 0:
                raise HTTPException(503, "maintenance_backend_not_ready")
            if (
                request.query_params.get("instance_id") != lease.instance_id
                or request.query_params.get("generation") != lease.generation
            ):
                raise HTTPException(409, "maintenance_generation_mismatch")

        @app.post("/api/maintenance/fence")
        async def fence(request: Request) -> JSONResponse:
            authorize(request)
            gate.fence(lease.instance_id, lease.generation)
            return JSONResponse(
                await gate.drain(getattr(app.state, "db", None)),
                headers={"Cache-Control": "no-store"},
            )

        @app.get("/api/maintenance/status")
        async def maintenance_status(request: Request) -> JSONResponse:
            authorize(request)
            if not gate.fenced:
                from fastapi import HTTPException

                raise HTTPException(409, "maintenance_fence_required")
            return JSONResponse(
                await gate.drain(getattr(app.state, "db", None)),
                headers={"Cache-Control": "no-store"},
            )

    @app.get("/api/readiness")
    async def readiness(request: Request) -> JSONResponse:
        matches = (
            request.query_params.get("instance_id") == lease.instance_id
            and request.query_params.get("generation") == lease.generation
        )
        ready = lease.ready and lease.fd >= 0 and matches
        return JSONResponse(
            {
                "ready": ready,
                "instance_id": lease.instance_id,
                "generation": lease.generation,
                "mode": mode,
                "runtime_enabled": mode == "normal",
                "admission_fenced": gate.fenced if mode == "normal" else True,
                "agents_paused": mode == "review",
            },
            status_code=200 if ready else 503,
            headers={"Cache-Control": "no-store"},
        )

    return app
