"""Explicit macOS reboot-gated reconciliation, not crash/DB repair or exit inference.

Same-uid code is trusted, as for the native private channel. No environment flag,
log, marker, PID search, or unlocked lease is evidence that old processes exited.
An arm receipt precedes a positively observed host-bound OS boot change. A fresh
canonical lease excludes newer conforming owners throughout reconciliation.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import plistlib
import stat
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from atc.core.home_lock import lock_path

if TYPE_CHECKING:
    from collections.abc import Iterator

ARM = "startup-reconciliation-arm.json"
# Extend the existing durable pause discriminator: v0.1.5 rejects the unfamiliar
# state instead of ignoring a new filename and silently reconnecting agents.
POLICY = "fresh-source-recovery.json"
ARCHIVE = "startup-reconciliation-original-intent.json"
MARKER = "maintenance-intent.json"
GUARD = "maintenance-intent.cleanup-pending"


def _host_boot() -> tuple[str, str]:
    """OS-owned identity only. No caller-supplied boot values in shipping CLI."""
    if sys.platform != "darwin":
        raise ValueError("startup_reconciliation_macos_only")
    boot = (
        subprocess.run(
            ["/usr/sbin/sysctl", "-n", "kern.bootsessionuuid"],
            check=True,
            capture_output=True,
            timeout=5,
        )
        .stdout.decode("ascii")
        .strip()
    )
    hardware = subprocess.run(
        ["/usr/sbin/ioreg", "-a", "-r", "-d", "1", "-c", "IOPlatformExpertDevice"],
        check=True,
        capture_output=True,
        timeout=5,
    ).stdout
    if len(hardware) > 65536:
        raise ValueError("startup_reconciliation_host_uncertain")
    host = plistlib.loads(hardware)[0]["IOPlatformUUID"]
    return str(UUID(host)), str(UUID(boot))


def _directory(home: Path) -> Path:
    if not home.is_absolute() or home.resolve(strict=True) != home:
        raise ValueError("startup_reconciliation_home_invalid")
    directory = home / ".atc"
    for path in (home, directory):
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise ValueError("startup_reconciliation_home_invalid")
    return directory


def _exists(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _read(path: Path) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o022
            or info.st_size > 4096
        ):
            raise ValueError("startup_reconciliation_record_invalid")
        data = os.read(fd, 4097)
        if len(data) > 4096:
            raise ValueError("startup_reconciliation_record_invalid")
        return data
    finally:
        os.close(fd)


def _write(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb", closefd=False) as stream:
            stream.write(data)
            stream.flush()
            os.fsync(fd)
        _sync(path.parent)
    finally:
        os.close(fd)


def _sync(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


@contextmanager
def _exclusive(home: Path) -> Iterator[Path]:
    directory = _directory(home)
    path = lock_path(home, create=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        actual, named = os.fstat(fd), path.lstat()
        if (
            not stat.S_ISREG(actual.st_mode)
            or actual.st_nlink != 1
            or (actual.st_dev, actual.st_ino) != (named.st_dev, named.st_ino)
        ):
            raise ValueError("startup_reconciliation_lease_invalid")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield directory
    finally:
        os.close(fd)


def _intent(directory: Path) -> bytes:
    # Narrow original-home startup case only. No selected/review/restored home,
    # transaction state, incomplete cleanup, or prior reconciliation is admitted.
    for name in (
        GUARD,
        POLICY,
        ARCHIVE,
        "transaction-state.json",
        "selected-home.json",
        "destination-selection.json",
        "recovery-review.json",
    ):
        if _exists(directory / name):
            raise ValueError("startup_reconciliation_other_state")
    from atc.backup.review import guard_incomplete

    guard_incomplete(directory.parent)
    if _exists(directory.parent / ".atc-review.json"):
        raise ValueError("startup_reconciliation_other_state")
    data = _read(directory / MARKER)
    record = json.loads(data)
    expected = {
        "protocol_version": 1,
        "phase": "intent",
        "purpose": "runtime_death",
        "current_generation": 1,
        "candidate_generation": 1,
        "rollback_generation": 1,
        "checkpoint": "unavailable",
        "activation_allowed": False,
    }
    # Exact types as well as fields (True == 1 must not admit malformed JSON).
    if (
        not isinstance(record, dict)
        or record.keys() != expected.keys()
        or any(type(record[k]) is not type(v) or record[k] != v for k, v in expected.items())
    ):
        raise ValueError("startup_reconciliation_unsupported_intent")
    return data


def _binding(home: Path, intent: bytes, host: str, boot: str) -> dict[str, Any]:
    info = home.stat()
    return {
        "protocol_version": 1,
        "home": str(home),
        "device": info.st_dev,
        "inode": info.st_ino,
        "intent": intent.decode("utf-8"),
        "host": host,
        "armed_boot": boot,
    }


def arm(home: Path, *, confirmed: bool) -> dict[str, bool]:
    """Retain intent and capture THIS boot. User must subsequently reboot."""
    if not confirmed:
        raise ValueError("startup_reconciliation_confirmation_required")
    with _exclusive(home) as directory:
        data = _intent(directory)
        host, boot = _host_boot()
        _write(directory / ARM, _json(_binding(home, data, host, boot)))
    return {"reboot_required": True, "reconciled": False}


def reconcile(home: Path, *, confirmed: bool) -> dict[str, bool]:
    """New boot + exact binding + exclusive lease, then pause before cleanup."""
    if not confirmed:
        raise ValueError("startup_reconciliation_confirmation_required")
    with _exclusive(home) as directory:
        data = _intent(directory)
        armed = json.loads(_read(directory / ARM))
        host, boot = _host_boot()
        if not isinstance(armed, dict) or not isinstance(armed.get("armed_boot"), str):
            raise ValueError("startup_reconciliation_arm_invalid")
        if _json(armed) != _json(_binding(home, data, host, armed["armed_boot"])):
            raise ValueError("startup_reconciliation_binding_mismatch")
        if boot == armed["armed_boot"]:
            raise ValueError("startup_reconciliation_reboot_required")
        # Archive is a separate synced byte-for-byte copy (not a mutable hardlink).
        # Any failed/interrupted publication conservatively leaves startup blocked.
        _write(directory / ARCHIVE, data)
        policy = {
            "version": 1,
            "state": "startup_reconciled_paused",
            "home": str(home),
            "agents_paused": True,
            "auto_resume": False,
            "host": host,
            "reconciled_boot": boot,
        }
        _write(directory / POLICY, _json(policy))
        # Same second-blocker protocol as native journal cleanup. No fallible sync
        # after final guard unlink: reported errors always leave a startup blocker.
        _write(directory / GUARD, data)
        (directory / MARKER).unlink()
        _sync(directory)
        (directory / GUARD).unlink()
    return {"agents_paused": True, "auto_resume": False, "reconciled": True}


def paused_policy(home: Path) -> bool:
    """Durable no-auto-resume policy, validated before resource lifespan entry."""
    path = home / ".atc" / POLICY
    if not _exists(path):
        return False
    _directory(home)
    record = json.loads(_read(path))
    if (
        not isinstance(record, dict)
        or type(record.get("version")) is not int
        or record.get("version") != 1
        or record.get("state") != "startup_reconciled_paused"
        or record.get("home") != str(home)
        or record.get("agents_paused") is not True
        or record.get("auto_resume") is not False
    ):
        raise ValueError("startup_reconciliation_policy_invalid")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("arm", "reconcile"))
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--confirm-reboot-recovery", action="store_true")
    args = parser.parse_args()
    try:
        result = (arm if args.action == "arm" else reconcile)(
            args.home,
            confirmed=args.confirm_reboot_recovery,
        )
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        # Fixed labels only: never expose paths, command output or OS identities.
        reasons = {
            "startup_reconciliation_reboot_required",
            "startup_reconciliation_confirmation_required",
            "startup_reconciliation_binding_mismatch",
            "startup_reconciliation_unsupported_intent",
            "startup_reconciliation_other_state",
            "startup_reconciliation_macos_only",
        }
        reason = (
            str(error) if str(error) in reasons else "startup_reconciliation_evidence_uncertain"
        )
        if isinstance(error, BlockingIOError):
            reason = "startup_reconciliation_owner_busy"
        parser.exit(2, reason + "; retain blockers; see reboot recovery runbook\n")
    sys.stdout.write(json.dumps(result) + "\n")


if __name__ == "__main__":
    main()
