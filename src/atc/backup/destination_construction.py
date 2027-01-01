"""Exact live dual-root construction capability; never activation/replay authority."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from atc.backup.activation import _read


def retained(home: Path, fd: int) -> None:
    if home.resolve(strict=True) != home:
        raise ValueError("restore_source_not_canonical")
    from atc.core.home_lock import lock_path

    path = lock_path(home)
    actual, expected = os.fstat(fd), path.stat(follow_symlinks=False)
    if (
        not stat.S_ISREG(actual.st_mode)
        or actual.st_nlink != 1
        or (actual.st_dev, actual.st_ino) != (expected.st_dev, expected.st_ino)
    ):
        raise ValueError("restore_source_lease_mismatch")
    probe = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            raise ValueError("restore_source_lease_not_retained")
    finally:
        os.close(probe)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


class RootIdentity:
    """Keep the actual directory alive, not just its sibling lease inode."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        self.validate()

    def validate(self) -> None:
        held, actual = os.fstat(self.fd), self.home.stat(follow_symlinks=False)
        if (
            not stat.S_ISDIR(actual.st_mode)
            or (held.st_dev, held.st_ino) != (actual.st_dev, actual.st_ino)
            or self.home.resolve(strict=True) != self.home
        ):
            raise ValueError("restore_root_identity_changed")

    def __del__(self) -> None:
        if hasattr(self, "fd"):
            os.close(self.fd)


@dataclass(frozen=True)
class SourceConstruction:
    home: Path
    fd: int
    destination: Path
    snapshots: tuple[tuple[str, bytes], ...]
    roots: tuple[RootIdentity, RootIdentity] = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "roots", (RootIdentity(self.home), RootIdentity(self.destination)))

    def validate_roots(self) -> None:
        for root in self.roots:
            root.validate()

    def revalidate(self) -> None:
        self.validate_roots()
        retained(self.home, self.fd)
        for directory in (self.home / ".atc", self.home / ".atc/native-checkpoint"):
            if directory.is_symlink():
                raise ValueError("restore_source_authority_stale")
        for root in (self.home, self.destination):
            if os.path.lexists(root / ".atc/maintenance-intent.cleanup-pending"):
                raise ValueError("maintenance_recovery_required")
        for name, expected in self.snapshots:
            if _read(self.home, name) != expected:
                raise ValueError("restore_source_authority_stale")
        for name, expected in self.snapshots:
            if name != ".atc/native-checkpoint/complete.json":
                continue
            for entry in json.loads(expected)["entries"]:
                artifact = entry["name"]
                if not isinstance(artifact, str) or Path(artifact).name != artifact:
                    raise ValueError("restore_source_checkpoint_invalid")
                if entry.get("kind") == "macos_appbundle":
                    # Bundle graph verified by the retained native owner at grant.
                    continue
                path = self.home / ".atc/native-checkpoint" / artifact
                if (
                    _read(path.parent, artifact, digest_only=True).hex() != entry["sha256"]
                    or path.stat().st_size != entry["bytes"]
                    or stat.S_IMODE(path.stat().st_mode) != entry["mode"]
                ):
                    raise ValueError("restore_source_checkpoint_invalid")


def validate_source(record: dict[str, Any], generation: int) -> SourceConstruction | None:
    keys = (
        "ATC_RESTORED_SOURCE_HOME",
        "ATC_RESTORED_SOURCE_LEASE",
        "ATC_RESTORED_SOURCE_CHECKPOINT",
        "ATC_RESTORED_SOURCE_MANIFEST",
    )
    if not any(key in os.environ for key in keys):
        return None
    source = Path(os.environ[keys[0]])
    fd = int(os.environ[keys[1]])
    retained(source, fd)
    names = (
        ".atc/maintenance-intent.json",
        ".atc/restored-source-transaction.json",
        ".atc/restored-source-checkpoint.json",
        ".atc/native-checkpoint/complete.json",
        ".atc/transaction-state.json",
    )
    snapshots = tuple((name, _read(source, name)) for name in names)
    intent, binding, checkpoint, manifest, phase = [json.loads(data) for _, data in snapshots]
    old = intent.get("current_generation")
    if (
        type(old) is not int
        or old <= 0
        or type(generation) is not int
        or generation != old + 1
        or type(intent.get("candidate_generation")) is not int
        or intent["candidate_generation"] != generation
        or type(intent.get("rollback_generation")) is not int
        or intent["rollback_generation"] != old + 2
        or intent.get("purpose") != "restore_activation"
        or binding.get("source_home") != str(source)
        or binding.get("source_journal") != str(source / names[0])
        or binding.get("state") != "source_stop_pending"
        or checkpoint.get("state") != "source_checkpointed"
        or phase.get("phase") != "checkpointed_before_mutation"
        or not isinstance(binding.get("operation_id"), str)
        or not binding["operation_id"]
        or checkpoint.get("operation_id") != binding["operation_id"]
        or hashlib.sha256(snapshots[2][1]).hexdigest() != os.environ[keys[2]]
        or hashlib.sha256(snapshots[3][1]).hexdigest() != os.environ[keys[3]]
    ):
        raise ValueError("restore_source_binding_mismatch")
    for item in (binding, checkpoint):
        if (
            type(item.get("source_generation")) is not int
            or item["source_generation"] != old
            or item.get("transaction_id") != record["transaction_id"]
            or item.get("destination") != record
            or item.get("auto_resume") is not False
            or item.get("runtime_enabled") is not False
        ):
            raise ValueError("restore_source_binding_mismatch")
    if (
        binding.get("candidate_generation") != generation
        or type(binding.get("candidate_generation")) is not int
        or type(binding.get("rollback_generation")) is not int
        or binding["rollback_generation"] != old + 2
        or checkpoint.get("agents_paused") is not True
        or source == Path(record["home"])
    ):
        raise ValueError("restore_source_binding_mismatch")
    # Native verified the full checkpoint (including any app-bundle graph) against
    # its immutable in-memory manifest immediately before granting these digests.
    if not isinstance(manifest.get("entries"), list) or len(manifest["entries"]) != 3:
        raise ValueError("restore_source_checkpoint_invalid")
    authority = SourceConstruction(source, fd, Path(record["home"]), snapshots)
    authority.revalidate()
    return authority
