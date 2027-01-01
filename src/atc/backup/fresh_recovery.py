"""Explicit offline escape hatch: NEW paused home, never repair/adopt old custody.

Only empty-runtime homes qualify. Original homes, intent, routing, checkpoints and
reservations are never changed. Same-user/cooperating-writer boundary, as staging.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import sqlite3
import stat
import sys
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from atc.backup.activation import _read
from atc.backup.destination_construction import RootIdentity, retained
from atc.backup.restored_generation import _pause_database
from atc.backup.staging import _json, _publish, _sync_dir
from atc.core.home_ownership import HomeLease

if TYPE_CHECKING:
    from collections.abc import Iterator

POLICY = ".atc/fresh-source-recovery.json"


@contextmanager
def _offline(home: Path) -> Iterator[RootIdentity]:
    """Fresh exclusion, NOT inherited child or startup authority; ignore no lock."""
    root = RootIdentity(home)
    from atc.core.home_lock import lock_path

    path = lock_path(home)
    # Recovery requires an established lock, not a newly manufactured proof.
    fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("fresh_recovery_home_still_owned") from error
        retained(home, fd)
        root.validate()
        yield root
        root.validate()
        retained(home, fd)
    finally:
        os.close(fd)


def _empty(home: Path) -> None:
    """No retained provider identities, including terminal rows, can be guessed idle."""
    _read(home, "atc.db", digest_only=True)
    for suffix in ("-wal", "-shm", "-journal"):
        if os.path.lexists(home / ("atc.db" + suffix)):
            raise ValueError("fresh_recovery_database_sidecars_ambiguous")
    with closing(
        sqlite3.connect((home / "atc.db").as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("fresh_recovery_database_invalid")
        for table in ("sessions", "provider_helper_runs"):
            if db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() is not None:
                raise ValueError("fresh_recovery_retained_runtime_ambiguous")


def _document(home: Path, name: str) -> dict[str, Any]:
    value = json.loads(_read(home, name, limit=65536))
    if not isinstance(value, dict):
        raise ValueError("fresh_recovery_binding_invalid")
    return value


def prepare_fresh_source(
    source: Path, output: Path, operation: str, transaction: str, *, confirmed: bool
) -> dict[str, Any]:
    """Copy the pre-restore DB only, without selecting, launching or clearing old homes.

    Late failures retain an output blocker. Retrying cannot overwrite partial output.
    This intentionally discards destination changes, settings and executable payloads.
    """
    if confirmed is not True:
        raise ValueError("explicit_confirmation_required")
    if not operation or not transaction or source.resolve(strict=True) != source:
        raise ValueError("fresh_recovery_binding_invalid")
    if not output.is_absolute() or output.parent.resolve(strict=True) != output.parent:
        raise ValueError("fresh_recovery_output_not_canonical")
    parent = output.parent.stat()
    if parent.st_uid != os.getuid() or stat.S_IMODE(parent.st_mode) & 0o077:
        raise ValueError("fresh_recovery_output_parent_not_private")
    if os.path.lexists(output):
        raise ValueError("fresh_recovery_output_exists")
    binding = _document(source, ".atc/restored-source-transaction.json")
    destination_record = binding.get("destination")
    if not isinstance(destination_record, dict) or not isinstance(
        destination_record.get("home"), str
    ):
        raise ValueError("fresh_recovery_binding_invalid")
    destination = Path(destination_record["home"])
    if not destination.is_absolute() or destination.resolve(strict=True) != destination:
        raise ValueError("fresh_recovery_destination_ambiguous")
    if source == destination or source in destination.parents or destination in source.parents:
        raise ValueError("fresh_recovery_roots_overlap")
    if any(
        root == output or root in output.parents or output in root.parents
        for root in (source, destination)
    ):
        raise ValueError("fresh_recovery_output_overlaps")
    with ExitStack() as stack:
        roots = [stack.enter_context(_offline(home)) for home in sorted((source, destination))]
        # Re-read after both leases, so a pre-lock transaction cannot select a new root.
        if _document(source, ".atc/restored-source-transaction.json") != binding:
            raise ValueError("fresh_recovery_binding_changed")
        checkpoint = _document(source, ".atc/restored-source-checkpoint.json")
        old = binding.get("source_generation")
        if (
            type(old) is not int
            or old <= 0
            or binding.get("source_home") != str(source)
            or binding.get("operation_id") != operation
            or binding.get("transaction_id") != transaction
            or checkpoint.get("operation_id") != operation
            or checkpoint.get("transaction_id") != transaction
            or checkpoint.get("source_generation") != old
            or checkpoint.get("state") != "source_checkpointed"
            or checkpoint.get("destination") != binding.get("destination")
        ):
            raise ValueError("fresh_recovery_binding_invalid")
        for home in (source, destination):
            if (home / ".atc").is_symlink():
                raise ValueError("fresh_recovery_metadata_ambiguous")
            _empty(home)
        candidates = [
            source / ".atc/native-checkpoint",
            source / f".atc/native-history-{old}-{old + 1}/native-checkpoint",
        ]
        available = [p for p in candidates if os.path.lexists(p)]
        if len(available) != 1 or available[0].resolve(strict=True) != available[0]:
            raise ValueError("fresh_recovery_checkpoint_ambiguous")
        saved = available[0]
        manifest = _document(saved, "complete.json")
        entries = manifest.get("entries")
        if (
            manifest.get("home") != str(source)
            or manifest.get("generation") != old
            or manifest.get("purpose") != "restore_activation"
            or not isinstance(entries, list)
        ):
            raise ValueError("fresh_recovery_checkpoint_invalid")
        database_entries = [
            entry
            for entry in entries
            if isinstance(entry, dict) and entry.get("name") == "database"
        ]
        if len(database_entries) != 1:
            raise ValueError("fresh_recovery_checkpoint_invalid")
        entry = database_entries[0]
        database = _read(saved, "database")
        digest = hashlib.sha256(database).hexdigest()
        if (
            entry.get("sha256") != digest
            or entry.get("bytes") != len(database)
            or entry.get("source") != str(source / "atc.db")
        ):
            raise ValueError("fresh_recovery_checkpoint_invalid")
        for root in roots:
            root.validate()
        # A parent reservation blocks the mkdir/first-marker crash window.
        reservation = output.parent / (".atc-stage-" + output.name + ".json")
        policy = {
            "version": 1,
            "state": "fresh_source_prepared",
            "source_home": str(source),
            "discarded_destination": str(destination),
            "operation_id": operation,
            "transaction_id": transaction,
            "home": str(output),
            "source_database_sha256": digest,
            "agents_paused": True,
            "auto_resume": False,
        }
        _publish(reservation, _json(policy))
        output.mkdir(mode=0o700)
        _sync_dir(output.parent)
        output_root = RootIdentity(output)
        stack.enter_context(closing(HomeLease(output)))
        _publish(output / ".atc-staging-incomplete.json", _json(policy))
        _publish(output / "atc.db", database)
        # Check the original checkpoint BEFORE any transformation could clear
        # provider identity rows. A checkpoint is evidence, never idle proof.
        _empty(output)
        _pause_database(output)
        (output / ".atc").mkdir(mode=0o700)
        _publish(output / POLICY, _json(policy))
        for root in roots:
            root.validate()
        # Only our fresh, exact output blockers are retired. Original blockers stay.
        for path in (output / ".atc-staging-incomplete.json", reservation):
            output_root.validate()
            if _read(path.parent, path.name) != _json(policy):
                raise ValueError("fresh_recovery_output_changed")
            path.unlink()
            _sync_dir(path.parent)
        return policy


def paused_policy(home: Path) -> bool:
    if not os.path.lexists(home / POLICY):
        return False
    if (home / ".atc").is_symlink():
        raise ValueError("fresh_recovery_policy_invalid")
    value = _document(home, POLICY)
    if value.get("state") == "startup_reconciled_paused":
        from atc.core.startup_reconciliation import paused_policy as startup_paused_policy

        return startup_paused_policy(home)
    if (
        value.get("version") != 1
        or value.get("state") != "fresh_source_prepared"
        or value.get("home") != str(home)
        or value.get("agents_paused") is not True
        or value.get("auto_resume") is not False
    ):
        raise ValueError("fresh_recovery_policy_invalid")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Prepare a NEW paused home from an empty-runtime preserved source. "
            "Never repairs original homes."
        )
    )
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--operation", required=True)
    parser.add_argument("--transaction", required=True)
    parser.add_argument("--confirm-discard-destination", action="store_true")
    args = parser.parse_args()
    try:
        result = prepare_fresh_source(
            args.source,
            args.output,
            args.operation,
            args.transaction,
            confirmed=args.confirm_discard_destination,
        )
    except ValueError as error:
        reason = str(error)
        if not reason.startswith("fresh_recovery_") and reason != "explicit_confirmation_required":
            reason = "fresh_recovery_evidence_invalid"
        sys.stderr.write(reason + "\n")
        raise SystemExit(1) from None
    except (OSError, sqlite3.Error, KeyError, TypeError):
        # The native caller gets bounded, non-sensitive refusal; no traceback/paths.
        sys.stderr.write(
            "fresh_recovery_refused: custody, binding, checkpoint "
            "or empty-runtime proof unavailable\n"
        )
        raise SystemExit(1) from None
    sys.stdout.write(json.dumps(result) + "\n")


if __name__ == "__main__":
    main()
