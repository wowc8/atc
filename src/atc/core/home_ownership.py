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
            for name in ("maintenance-intent.json", "maintenance-intent.cleanup-pending"):
                try:
                    (self.home / ".atc" / name).lstat()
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

    @classmethod
    def inherited_replacement(cls, home: Path, fd: int, generation: int) -> HomeLease:
        """Adopt native-retained canonical description; never reopen/unlock."""
        import json

        lease = cls.__new__(cls)
        lease.home = home.resolve(strict=True)
        path = lease.home.parent / (".atc-backend-" + lease.home.name + ".lock")
        actual, expected = os.fstat(fd), path.stat(follow_symlinks=False)
        if (
            not stat.S_ISREG(actual.st_mode)
            or actual.st_nlink != 1
            or (actual.st_dev, actual.st_ino) != (expected.st_dev, expected.st_ino)
        ):
            raise ValueError("replacement_lease_mismatch")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        from atc.backup.restored_runtime import identity

        restored_identity = identity(lease.home)
        if restored_identity is None:
            record = json.loads((lease.home / ".atc/maintenance-intent.json").read_bytes())
            if record.get("purpose") != "signed_update" or generation not in (
                record.get("candidate_generation"),
                record.get("rollback_generation"),
            ):
                raise ValueError("replacement_intent_mismatch")
        lease.fd = os.dup(fd)
        os.close(fd)
        os.set_inheritable(lease.fd, False)
        lease.generation = str(uuid4())
        lease.instance_id = str(uuid5(NAMESPACE_URL, lease.home.as_uri()))
        lease.ready = False
        lease.replacement = True
        if restored_identity is not None:
            lease.instance_id = restored_identity["instance_id"]
            lease.generation = restored_identity["generation"]
        return lease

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
        if getattr(lease, "replacement", False):
            gate.fence(lease.instance_id, lease.generation)
            app.state.replacement_pending = True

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
