"""Private native-restored startup authority. Ordinary startup remains blocked."""

from __future__ import annotations

import json
import os
import stat
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from atc.backup.activation import _read
from atc.backup.destination_construction import SourceConstruction, validate_source
from atc.backup.restored_generation import RECEIPT

# Set only after inherited canonical lease and exact artifacts are validated.
_authority: ContextVar[dict[str, Any] | None] = ContextVar("restored_authority", default=None)

_source: ContextVar[SourceConstruction | None] = ContextVar("restored_source", default=None)


def authorized_source(root: Path, destination: Path) -> bool:
    capability = _source.get()
    if capability is None or not authorized(destination) or root != capability.home:
        return False
    capability.revalidate()
    return destination == capability.destination


def policy_source(home: Path) -> Path:
    """Expose only the exact revalidated live routing root to settings startup."""
    source = _source.get()
    if source is None or not authorized(home) or source.destination != home:
        raise ValueError("restore_local_policy_binding_unavailable")
    source.revalidate()
    return source.home


def authorized(home: Path) -> bool:
    record = _authority.get()
    return record is not None and str(home) == record["home"]


def validate(home: Path, fd: int, transaction: str) -> dict[str, Any]:
    import fcntl
    import hashlib

    if home.resolve(strict=True) != home:
        raise ValueError("restore_home_not_canonical")
    from atc.core.home_lock import lock_path

    lock = lock_path(home)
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
        not isinstance(record, dict)
        or record["version"] != 1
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
    source = validate_source(record, int(os.environ["ATC_REPLACEMENT_GENERATION"]))
    token = _authority.set(record)
    source_token = _source.set(source)
    try:
        app = normal_app()
        app.state.restored_construction = source
        app.state.restored_receipt = record
        _bind_paused_inventory(app, record)
        return app
    finally:
        _source.reset(source_token)
        _authority.reset(token)


def _bind_paused_inventory(app: Any, record: dict[str, Any]) -> None:
    """Authorize historical identities only in this isolated, never-resumed generation.

    This is NOT provider evidence about the source's retained processes. These
    records were copied offline, detached and digest-validated under destination
    custody. The sticky admission fence excludes independent runtime inputs in
    this generation. No live-source gate receives this capability.
    """
    import asyncio
    import sqlite3
    from contextlib import closing

    from atc.runtime.quiescence import (
        QuiescenceEvidence,
        QuiescenceRequest,
        QuiescenceState,
        RetainedRuntime,
    )

    lease = app.state.home_lease
    gate = app.state.maintenance
    if not authorized(lease.home) or not lease.replacement or not gate.fenced:
        raise ValueError("restore_paused_authority_missing")
    # Read-only, before lifespan resources start; validated offline DB only.
    with closing(sqlite3.connect((lease.home / "atc.db").as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute(
            "SELECT status,id,provider,host,tmux_pane,tmux_session,auto_accept,alternate_on "
            "FROM sessions"
        ).fetchall()
    if any(
        row[0] not in {"completed", "cancelled", "error", "disconnected"}
        or any(value is not None for value in row[3:6])
        or row[6] != 0
        or row[7] != 0
        for row in rows
    ):
        raise ValueError("restore_inventory_not_paused")
    inventory = frozenset(RetainedRuntime(*row[1:5]) for row in rows)
    expected = (record["identity"]["instance_id"], record["identity"]["generation"])

    async def inspect(identity: RetainedRuntime, request: QuiescenceRequest) -> QuiescenceEvidence:
        # Fresh observation, no await: custody/fence cannot change across this
        # evidence interval through admitted runtime work. Admission validates the
        # request, identities, expiry and inflight count again after all awaits.
        isolated = (
            lease.fd >= 0
            and gate.fenced
            and not gate.inflight
            and app.state.replacement_pending
            and (lease.instance_id, lease.generation) == expected
            and (gate.instance_id, gate.generation) == expected
            and (request.instance_id, request.generation) == expected
            and identity in inventory
        )
        state = QuiescenceState.QUIESCENT if isolated else QuiescenceState.UNKNOWN
        return QuiescenceEvidence(
            identity, state, request, asyncio.get_running_loop().time(), request.deadline
        )

    gate.quiescence_check = inspect


def main() -> None:
    import sys

    from atc.core.maintenance_shutdown import run

    if len(sys.argv) != 3 or sys.argv[1] != "--maintenance-restored-candidate":
        raise ValueError("restore_dispatch_invalid")
    os.environ["ATC_RESTORED_TRANSACTION"] = sys.argv[2]
    app = create_app()
    # Keep loopback/no-reload policy; use the validated desktop port override.
    run(app, host="127.0.0.1", port=app.state.settings.server.port, reload=False)


def identity(home: Path) -> dict[str, Any] | None:
    record = _authority.get()
    return record["identity"] if authorized(home) and record is not None else None
