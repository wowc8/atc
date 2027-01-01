"""Canonical ownership namespace shared with native home_lock.rs.

Never fall back on an open/flock error. Writable-parent homes retain the legacy
namespace. Relocation is only safe where legacy clients cannot create a lock.
"""
from __future__ import annotations

import hashlib
import os
import stat
from contextlib import suppress
from pathlib import Path

REGISTRY_PARENT = Path("/var/tmp")


def lock_path(home: Path, *, create: bool = False) -> Path:
    """Resolve an existing canonical home; validation never creates anything.

    A root-owned non-writable parent is an administrative trust boundary. Refuse
    any legacy entry there rather than inventing migration or split ownership.
    No environment/HOME override participates in the ownership namespace.
    """
    if home.resolve(strict=True) != home or not home.is_dir():
        raise ValueError("backend_home_not_canonical")
    legacy = home.parent / (".atc-backend-" + home.name + ".lock")
    parent = home.parent.stat()
    uid = os.geteuid()
    if not (
        uid != 0
        and parent.st_uid == 0
        and parent.st_mode & 0o022 == 0
        and not os.access(home.parent, os.W_OK)
    ):
        return legacy
    if home.stat().st_uid != uid:
        raise ValueError("backend_home_owner_mismatch")
    try:
        legacy.lstat()
    except FileNotFoundError:
        pass
    else:
        raise ValueError("backend_legacy_lock_requires_offline_reconciliation")
    registry = REGISTRY_PARENT.resolve(strict=True) / f"atc-home-leases-{uid}"
    if create:
        with suppress(FileExistsError):
            registry.mkdir(mode=0o700)
    info = registry.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o777 != 0o700:
        raise ValueError("backend_lock_registry_invalid")
    return registry / (hashlib.sha256(os.fsencode(home)).hexdigest() + ".lock")
