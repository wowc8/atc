"""Owned-channel DB snapshot only; never a whole-writer-exit or activation proof."""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Any

from atc.core.maintenance import Admission, MaintenanceRefused
from atc.state.db import ConnectionFactory


def _snapshot(source: Path, home: Path, suffix: str = "") -> Path:
    directory = home / ".atc"
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink() or directory.resolve() != home / ".atc":
        raise MaintenanceRefused("checkpoint_directory_invalid")
    home_fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(home_fd)  # Persist a newly created .atc directory entry as well.
    finally:
        os.close(home_fd)
    destination = directory / f"database-checkpoint{suffix}.sqlite3"
    deadline = time.monotonic() + 1.0
    # A separate reservation connection excludes even escaped SQLite writers
    # during the backup. It is not a process-exit proof and is never used as one.
    factory = ConnectionFactory(source, wal_mode=False)
    with factory.connection() as reservation:
        reservation.execute("PRAGMA busy_timeout=0")
        reservation.execute("BEGIN IMMEDIATE")
        try:
            fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            try:
                target_factory = ConnectionFactory(destination, wal_mode=False)
                with factory.connection() as reader, target_factory.connection() as target:

                    def progress(status: int, remaining: int, total: int) -> None:
                        if time.monotonic() >= deadline:
                            raise TimeoutError("checkpoint_budget_exceeded")

                    reader.backup(target, pages=128, progress=progress, sleep=0.01)
                    if target.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                        raise MaintenanceRefused("checkpoint_integrity_failed")
                os.fsync(fd)
                parent = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(parent)
                finally:
                    os.close(parent)
            finally:
                os.close(fd)
        finally:
            reservation.rollback()
    # Failed/partial entries intentionally remain no-clobber, never adopted.
    return destination


async def checkpoint(app: Any, gate: Admission) -> dict[str, object]:
    lease = getattr(app.state, "home_lease", None)
    if (
        lease is None
        or lease.fd < 0
        or (lease.instance_id, lease.generation) != (gate.instance_id, gate.generation)
    ):
        raise MaintenanceRefused("checkpoint_ownership_required")
    status = await gate.drain(app.state.db)
    if status["work"] != "idle":
        raise MaintenanceRefused("checkpoint_runtime_not_quiescent")
    async with app.state.db.execute("PRAGMA database_list") as cursor:
        databases = await cursor.fetchall()
    main = [row[2] for row in databases if row[1] == "main"]
    if len(main) != 1 or not main[0]:
        raise MaintenanceRefused("checkpoint_database_invalid")
    source = Path(main[0]).resolve(strict=True)
    if source.parent != lease.home:
        raise MaintenanceRefused("checkpoint_database_outside_home")
    # Every ordinary relaunch is a fresh owner too. Preserve prior snapshots;
    # no-clobber is per backend generation, never a single lifetime home slot.
    suffix = "-" + lease.generation
    task = asyncio.create_task(asyncio.to_thread(_snapshot, source, lease.home, suffix))
    try:
        destination = await asyncio.shield(task)
    except asyncio.CancelledError as cancellation:
        # Every join must be shielded: timeout and teardown may both cancel us.
        # Keep the worker strongly owned until its real thread releases the DB.
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break  # Retrieve the completed worker failure below.
        error = task.exception()
        if error is not None:
            raise cancellation from error
        raise cancellation
    return {
        **status,
        "database_checkpoint": str(destination),
        "database_source": str(source),
        "checkpoint_kind": "database_only",
        "activation_allowed": False,
    }
