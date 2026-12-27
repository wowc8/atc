"""Durable consent reservation for native restored-home activation.

This is preparation, NOT authority to start a runtime or replay recovered agents.
The existing review marker and all staged bytes remain intact. A pending record
blocks every review entry until the native transaction/recovery owner resolves it.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path
from uuid import uuid4

from atc.backup.review import MARKER, _inventory, _marker, guard_incomplete
from atc.backup.staging import _json, _publish
from atc.core.home_ownership import HomeLease

PENDING = ".atc-activation-pending.json"
FILES = ("source.db", "atc.db", "mapping-audit.json", MARKER)


def _read(home: Path, name: str, *, limit: int | None = None, digest_only: bool = False) -> bytes:
    fd = os.open(home / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise ValueError("Invalid activation artifact")
        if limit is not None and before.st_size > limit:
            raise ValueError("Activation metadata too large")
        if digest_only:
            data = hashlib.file_digest(stream, "sha256").digest()
        else:
            data = stream.read((limit + 1) if limit is not None else -1)
            if limit is not None and len(data) > limit:
                raise ValueError("Activation metadata too large")
        after = os.fstat(stream.fileno())
        current = (home / name).stat(follow_symlinks=False)
        if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
        ) or (after.st_dev, after.st_ino) != (current.st_dev, current.st_ino):
            raise ValueError("Activation artifact changed")
        return data


def _document(home: Path) -> dict[str, Any]:
    guard_incomplete(home)
    return _binding_document(home)


def _binding_document(home: Path) -> dict[str, Any]:
    """Revalidate bytes under custody; callers must enforce their transition guard."""
    receipt = json.loads(_read(home, "activation-receipt.json", limit=65536))
    if not isinstance(receipt, dict) or receipt.get("version") != 1:
        raise ValueError("Invalid activation receipt")
    files = {}
    for name in FILES:
        files[name] = _read(home, name, digest_only=True).hex()
    if receipt.get("files") != files:
        raise ValueError("Staged activation artifact changed")
    identity = _marker(home)
    audit = json.loads(_read(home, "mapping-audit.json", limit=16 * 1024**2))
    _inventory(home)
    binding = {
        "version": 1,
        "destination": str(home),
        "identity": identity,
        "files": files,
        "mapping_approval_sha256": audit["approval_sha256"],
        "archive_sha256": audit["artifact"]["archive_sha256"],
        "projects": audit["plan"]["projects"],
        "chosen_local_roots": audit["chosen_local_roots"],
        "root_mappings": audit["root_mappings"],
        "agents_paused": True,
        "auto_resume": False,
        "runtime_enabled": False,
    }
    return {**binding, "consent_sha256": hashlib.sha256(_json(binding)).hexdigest()}


def activation_plan(home: Path) -> dict[str, Any]:
    """Bind explicit consent to the exact staged mapping and destination identity."""
    if home.resolve(strict=True) != home:
        raise ValueError("Activation destination must be canonical")
    lease = HomeLease(home)
    try:
        return _document(home)
    finally:
        lease.close()


def prepare_activation(home: Path, document: dict[str, Any]) -> dict[str, Any]:
    """Exclusively reserve a durable, fail-closed native transition; no DB mutation.

    Failure during publication deliberately leaves the pending path in place.
    Neither retry nor restart deletes it or infers a successful activation.
    """
    if home.resolve(strict=True) != home:
        raise ValueError("Activation destination must be canonical")
    lease = HomeLease(home)
    try:
        expected = _document(home)
        if _json(expected) != _json(document):
            raise ValueError("Stale activation consent; review the staged mapping again")
        record = {
            "version": 1,
            "state": "activation_prepared",
            "transaction_id": str(uuid4()),
            "document": expected,
        }
        _publish(home / PENDING, _json(record))
        return {**record, "agents_paused": True, "runtime_enabled": False}
    finally:
        lease.close()
