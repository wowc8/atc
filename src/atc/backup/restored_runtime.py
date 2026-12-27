"""Private native-restored startup authority. Ordinary startup remains blocked."""

from __future__ import annotations

import json
import os
import stat
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from atc.backup.activation import _read
from atc.backup.restored_generation import RECEIPT

# Set only after inherited canonical lease and exact artifacts are validated.
_authority: ContextVar[dict[str, Any] | None] = ContextVar("restored_authority", default=None)


def authorized(home: Path) -> bool:
    record = _authority.get()
    return record is not None and str(home) == record["home"]


def validate(home: Path, fd: int, transaction: str) -> dict[str, Any]:
    import fcntl
    import hashlib

    if home.resolve(strict=True) != home:
        raise ValueError("restore_home_not_canonical")
    lock = home.parent / (".atc-backend-" + home.name + ".lock")
    actual, expected = os.fstat(fd), lock.stat(follow_symlinks=False)
    if (
        not stat.S_ISREG(actual.st_mode)
        or actual.st_nlink != 1
        or (actual.st_dev, actual.st_ino) != (expected.st_dev, expected.st_ino)
    ):
        raise ValueError("restore_lease_mismatch")
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    for relative in (
        ".atc/maintenance-intent.json",
        ".atc/maintenance-intent.cleanup-pending",
        ".atc-review.json",
        ".atc-activation-pending.json",
    ):
        if os.path.lexists(home / relative):
            raise ValueError("restore_recovery_required")
    record = json.loads(_read(home, RECEIPT))
    if (
        record["version"] != 1
        or record["state"] != "generation_materialized"
        or record["home"] != str(home)
        or record["transaction_id"] != transaction
        or record["agents_paused"] is not True
        or record["auto_resume"] is not False
        or record["runtime_enabled"] is not False
        or record["database_sha256"] != hashlib.sha256(_read(home, "atc.db")).hexdigest()
    ):
        raise ValueError("restore_receipt_mismatch")
    policy = {k: v for k, v in record.items() if k not in {"state", "database_sha256"}}
    from atc.backup.review import INCOMPLETE, staging_reservation

    if json.loads(_read(home, INCOMPLETE)) != policy:
        raise ValueError("restore_blocker_mismatch")
    reservation = staging_reservation(home)
    if reservation.is_symlink() or json.loads(reservation.read_bytes()) != policy:
        raise ValueError("restore_reservation_mismatch")
    return record


def create_app() -> Any:
    """Selected private dispatch only; no webview argument or automatic replay."""
    from atc.api.app import create_app as normal_app

    home = Path(os.environ["ATC_HOME"])
    fd = int(os.environ["ATC_REPLACEMENT_LEASE"])
    record = validate(home, fd, os.environ["ATC_RESTORED_TRANSACTION"])
    token = _authority.set(record)
    try:
        return normal_app()
    finally:
        _authority.reset(token)


def main() -> None:
    import sys

    from atc.core.maintenance_shutdown import run

    if len(sys.argv) != 3 or sys.argv[1] != "--maintenance-restored-candidate":
        raise ValueError("restore_dispatch_invalid")
    os.environ["ATC_RESTORED_TRANSACTION"] = sys.argv[2]
    app = create_app()
    # Private candidate never enables reload or uses restored network settings.
    run(app, host="127.0.0.1", port=8420, reload=False)


def identity(home: Path) -> dict[str, Any] | None:
    record = _authority.get()
    return record["identity"] if authorized(home) and record is not None else None
