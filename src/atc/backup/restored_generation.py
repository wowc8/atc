"""Offline materialization seam for a future native restored-home transaction.

No runtime authority is created: both homes remain persistently startup-blocked.
Call synchronously off the application event loop, in the existing trusted,
same-user/cooperating-writer filesystem boundary. Never use on a live database.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
from contextlib import closing
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

if TYPE_CHECKING:
    from pathlib import Path

from atc.backup.activation import PENDING, _binding_document, _read
from atc.backup.review import INCOMPLETE, _inventory, staging_reservation
from atc.backup.staging import _json, _publish, _sync_dir
from atc.core.home_ownership import HomeLease

RECEIPT = "generation-receipt.json"


def _boundary(name: str) -> None:
    """Deterministic failure seam; production performs no callbacks."""


def _prepared(home: Path, transaction_id: str) -> dict[str, Any]:
    if str(UUID(transaction_id)) != transaction_id:
        raise ValueError("Invalid activation transaction")
    for path in (home / INCOMPLETE, staging_reservation(home)):
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        raise ValueError("Incomplete activation source")
    record = json.loads(_read(home, PENDING, limit=32 * 1024**2))
    if (
        not isinstance(record, dict)
        or set(record) != {"version", "state", "transaction_id", "document"}
        or type(record["version"]) is not int
        or record["version"] != 1
        or record["state"] != "activation_prepared"
        or record["transaction_id"] != transaction_id
        or _json(record["document"]) != _json(_binding_document(home))
    ):
        raise ValueError("Invalid or stale prepared activation")
    return record


def _pause_database(home: Path) -> None:
    # Like staging.py, this is a new private OFFLINE copy, not a live
    # ConnectionFactory database. No migration, service or provider is constructed.
    with closing(sqlite3.connect(home / "atc.db")) as conn, conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            "UPDATE sessions SET status=CASE WHEN status IN "
            "('completed','cancelled','error','disconnected') THEN status ELSE 'disconnected' END, "
            "host=NULL,tmux_session=NULL,tmux_pane=NULL,alternate_on=0,auto_accept=0"
        )
        conn.execute("UPDATE session_heartbeats SET health='stopped'")
        conn.execute("UPDATE leaders SET status='stopped',session_id=NULL")
        conn.execute(
            "UPDATE tasks SET status='blocked',assigned_to=NULL "
            "WHERE status NOT IN ('done','cancelled')"
        )
        conn.execute(
            "UPDATE task_graphs SET status='error',assigned_ace_id=NULL "
            "WHERE status NOT IN ('done','error')"
        )
        conn.execute(
            "UPDATE task_assignments SET status='failed',dispatch_verified=0,"
            "ace_reported_active=0,assignment_accepted=0,startup_readiness_state='interrupted',"
            "dispatch_delivery_state='interrupted',blocker_reason='restored_home_paused' "
            "WHERE status NOT IN ('done','failed')"
        )
        conn.execute(
            "UPDATE provider_helper_runs SET status='cancelled' "
            "WHERE status IN ('requested','running')"
        )
        # These runs lost their executor, not their historical output/counters.
        # Use existing terminal states without inventing a completion timestamp.
        conn.execute("UPDATE qa_loop_runs SET status='failed' WHERE status='running'")
        conn.execute("UPDATE memory_consolidation_runs SET status='error' WHERE status='running'")
        # Operations (including accepted/queued responses) are historical request
        # receipts, not a replay queue. Preserve their payload/status consistency.
        # Likewise preserve usage_source_offsets as historical high-water marks:
        # resetting/deleting them could double count old usage. Paused startup
        # must not start the ingestion service that consumes these machine keys.
        # Restored configuration is not executable authority in the new home.
        # The original config/history stays byte-for-byte in the staged home.
        conn.execute("DELETE FROM config")
    fd = os.open(home / "atc.db", os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    _sync_dir(home)
    _inventory(home)


def materialize_generation(home: Path, transaction_id: str) -> dict[str, Any]:
    """Make a separate paused DB from exact prepared artifacts, never overwrite.

    The staged-home lease covers revalidation through receipt publication; the
    new home's lease covers every database write. These are OFFLINE custodians,
    not the continuous live-source/native handoff required for actual activation.
    A retained parent reservation closes mkdir/first-marker crashes. Both it and
    the in-home blocker deliberately survive success until native recovery exists.
    Retry never adopts, deletes or overwrites either complete or partial output.
    """
    if home.resolve(strict=True) != home:
        raise ValueError("Activation source must be canonical")
    info = home.parent.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise ValueError("Activation parent must be private and owned")
    source_lease = HomeLease(home)
    try:
        record = _prepared(home, transaction_id)
        candidate = home.parent / (home.name + "-normal-" + transaction_id)
        identity = {
            "instance_id": record["document"]["identity"]["instance_id"],
            "generation": str(uuid4()),
        }
        policy = {
            "version": 1,
            "transaction_id": transaction_id,
            "source_home": str(home),
            "home": str(candidate),
            "consent_sha256": record["document"]["consent_sha256"],
            "identity": identity,
            "agents_paused": True,
            "auto_resume": False,
            "runtime_enabled": False,
        }
        # Do not leave a reservation beside an already existing candidate.
        try:
            candidate.lstat()
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError(candidate)
        _publish(staging_reservation(candidate), _json(policy))
        _boundary("reservation")
        candidate.mkdir(mode=0o700)
        _sync_dir(candidate.parent)
        _boundary("home")
        _publish(candidate / INCOMPLETE, _json(policy))
        _boundary("blocker")
        candidate_lease = HomeLease(candidate)
        try:
            database = _read(home, "atc.db")
            if hashlib.sha256(database).hexdigest() != record["document"]["files"]["atc.db"]:
                raise ValueError("Activation database changed before copy")
            _publish(candidate / "atc.db", database)
            _boundary("database")
            _pause_database(candidate)
            _boundary("paused")
            # Revalidate all original artifacts again before advertising completion.
            _prepared(home, transaction_id)
            receipt = {
                **policy,
                "state": "generation_materialized",
                "database_sha256": _read(candidate, "atc.db", digest_only=True).hex(),
            }
            _publish(candidate / RECEIPT, _json(receipt))
            _boundary("receipt")
            return receipt
        finally:
            candidate_lease.close()
    finally:
        source_lease.close()
