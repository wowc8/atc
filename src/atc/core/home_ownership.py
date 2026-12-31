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

    replacement: bool = False
    native_generation: int = 0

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
        lease = cls.__new__(cls)
        lease.home = home.resolve(strict=True)
        lease.fd = fd
        lease.replacement = True
        lease.native_generation = generation
        lease.validate_replacement()
        lease.fd = os.dup(fd)
        os.close(fd)
        os.set_inheritable(lease.fd, False)
        lease.generation = str(uuid4())
        lease.instance_id = str(uuid5(NAMESPACE_URL, lease.home.as_uri()))
        lease.ready = False
        from atc.backup.restored_runtime import identity

        restored_identity = identity(lease.home)
        if restored_identity is not None:
            lease.instance_id = restored_identity["instance_id"]
            lease.generation = restored_identity["generation"]
        return lease

    def validate_replacement(self) -> None:
        """Recheck exact canonical descriptor and intent before config/resources."""
        import json

        if not getattr(self, "replacement", False) or self.fd < 0:
            raise ValueError("replacement_lease_mismatch")
        path = self.home.parent / (".atc-backend-" + self.home.name + ".lock")
        actual, expected = os.fstat(self.fd), path.stat(follow_symlinks=False)
        if (
            not stat.S_ISREG(actual.st_mode)
            or actual.st_nlink != 1
            or (actual.st_dev, actual.st_ino) != (expected.st_dev, expected.st_ino)
        ):
            raise ValueError("replacement_lease_mismatch")
        # Environment plus a freshly opened FD is not retained inheritance.
        probe = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
        try:
            try:
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                pass
            else:
                raise ValueError("replacement_lease_not_retained")
        finally:
            os.close(probe)
        fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        from atc.backup.restored_runtime import authorized

        if authorized(self.home):
            # Construction-scoped receipt authority is NOT signed-update intent.
            # Retained canonical descriptor checks above apply to both paths.
            from atc.backup.review import guard_maintenance_intent

            guard_maintenance_intent(self.home)
            return
        parent = self.home / ".atc"
        marker = parent / "maintenance-intent.json"
        if parent.is_symlink() or marker.is_symlink() or not marker.is_file():
            raise ValueError("replacement_intent_mismatch")
        if marker.stat().st_size > 4096 or os.path.lexists(
            parent / "maintenance-intent.cleanup-pending"
        ):
            raise ValueError("replacement_intent_mismatch")
        record = json.loads(marker.read_bytes())
        restore_rollback = False
        if isinstance(record, dict) and record.get("purpose") == "restore_activation":
            state_path = parent / "transaction-state.json"
            if (
                state_path.is_symlink()
                or not state_path.is_file()
                or state_path.stat().st_size > 4096
            ):
                raise ValueError("replacement_intent_mismatch")
            state = json.loads(state_path.read_bytes())
            old = record.get("current_generation")
            rollback = record.get("rollback_generation")
            restore_rollback = (
                type(old) is int
                and old > 0
                and type(rollback) is int
                and rollback == old + 2 == self.native_generation
                and type(record.get("candidate_generation")) is int
                and record["candidate_generation"] == old + 1
                and isinstance(state, dict)
                and state.get("phase")
                in (
                    f"restore_source_restart_pending_{rollback}",
                    f"restore_source_ready_paused_{rollback}",
                )
            )
        if (
            not isinstance(record, dict)
            or (record.get("purpose") != "signed_update" and not restore_rollback)
            or type(self.native_generation) is not int
            or self.native_generation <= 0
            or not any(
                type(record.get(key)) is int and record[key] == self.native_generation
                for key in ("candidate_generation", "rollback_generation")
            )
        ):
            raise ValueError("replacement_intent_mismatch")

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
        from atc.core.ordinary_quit import complete as complete_quit

        lease.close()
        complete_quit(app)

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
