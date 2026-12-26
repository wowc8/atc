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
        try:
            # Same fixed marker as native startup. Any entry is unresolved;
            # never parse/adopt/repair it, including dangling links and directories.
            try:
                (self.home / ".atc" / "maintenance-intent.json").lstat()
            except FileNotFoundError:
                pass
            else:
                raise ValueError("maintenance_intent_unresolved")
        except BaseException:
            os.close(self.fd)
            self.fd = -1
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
    original = app.router.lifespan_context
    gate = getattr(app.state, "maintenance", None)
    if gate is not None:
        if mode != "normal" or gate.inflight or gate.fenced:
            raise ValueError("maintenance_ownership_binding_invalid")
        # Bind the already-installed authoritative gate before any resource or
        # owned-channel start. Do not create a parallel admission owner.
        gate.instance_id = lease.instance_id
        gate.generation = lease.generation

    @asynccontextmanager
    async def owned_lifespan(app: FastAPI) -> Any:
        try:
            async with original(app):
                lease.ready = True
                try:
                    yield
                finally:
                    lease.ready = False
                    if gate is not None:
                        gate.fence(lease.instance_id, lease.generation)
        except ValueError:
            # Review validation closes its read-only connection before raising.
            # Cancellation and arbitrary runtime failures still retain ownership.
            if mode == "review":
                lease.close()
            raise
        from atc.core.maintenance_shutdown import complete

        complete(app, lease)
        lease.close()

    app.router.lifespan_context = owned_lifespan
    app.state.home_lease = lease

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
            },
            status_code=200 if ready else 503,
            headers={"Cache-Control": "no-store"},
        )

    return app
