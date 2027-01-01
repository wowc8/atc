"""Lock location compatibility; filesystem changes are confined to disposable homes."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from atc.core import home_lock
from atc.core.home_ownership import HomeLease


@pytest.fixture
def protected(tmp_path, monkeypatch):
    home = tmp_path / "Madison"
    home.mkdir()
    # Model root-owned, non-writable /Users, without changing system permissions.
    original_stat = Path.stat

    def metadata(path, *args, **kwargs):
        result = original_stat(path, *args, **kwargs)
        if path == tmp_path:
            fields = list(result)
            fields[0] = 0o40755
            fields[4] = 0
            return os.stat_result(fields)
        return result

    monkeypatch.setattr(Path, "stat", metadata)
    original_access = os.access
    monkeypatch.setattr(
        os, "access", lambda path, mode: False if path == tmp_path else original_access(path, mode)
    )
    monkeypatch.setattr(home_lock, "REGISTRY_PARENT", tmp_path / "registry-parent")
    home_lock.REGISTRY_PARENT.mkdir()
    return home


def test_protected_parent_startup_does_not_open_sibling(protected, monkeypatch):
    home = protected
    sibling = home.parent / (".atc-backend-" + home.name + ".lock")
    original_open = os.open

    def restricted_open(path, *args, **kwargs):
        if Path(path) == sibling:
            raise PermissionError("/Users is not writable")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", restricted_open)
    before = list(home.iterdir())
    lease = HomeLease(home)
    try:
        path = home_lock.lock_path(home)
        assert path.parent != home.parent
        assert path.name == hashlib.sha256(os.fsencode(home)).hexdigest() + ".lock"
        assert not sibling.exists()
        assert list(home.iterdir()) == before
        assert path.stat().st_mode & 0o777 == 0o600
        assert path.parent.stat().st_mode & 0o777 == 0o700
        with pytest.raises(BlockingIOError):
            HomeLease(home)
        # A separate process, not just another object, observes kernel exclusion.
        child = subprocess.run(
            [sys.executable, "-c", "import os,fcntl,sys; f=os.open(sys.argv[1],os.O_RDWR); "
             "fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)", str(path)],
            capture_output=True, check=False,
        )
        assert child.returncode != 0
        assert b"BlockingIOError" in child.stderr
    finally:
        lease.close()
    HomeLease(home).close()


def test_validation_never_creates_registry_or_missing_lock(protected):
    from atc.backup.fresh_recovery import _offline

    root = home_lock.REGISTRY_PARENT
    with pytest.raises(FileNotFoundError), _offline(protected):
        pass
    assert list(root.iterdir()) == []
    path = home_lock.lock_path(protected, create=True)
    with pytest.raises(FileNotFoundError), _offline(protected):
        pass
    assert not path.exists()
    lease = HomeLease(protected)
    try:
        with pytest.raises(ValueError, match="home_still_owned"), _offline(protected):
            pass
    finally:
        lease.close()
    with _offline(protected):
        pass


@pytest.mark.parametrize("kind", ["file", "directory", "symlink"])
def test_protected_legacy_entry_refuses_without_migration(protected, kind):
    legacy = protected.parent / ".atc-backend-Madison.lock"
    if kind == "file":
        legacy.write_bytes(b"preserved")
    elif kind == "directory":
        legacy.mkdir()
    else:
        legacy.symlink_to(protected.parent / "absent")
    with pytest.raises(ValueError, match="legacy_lock_requires_offline_reconciliation"):
        HomeLease(protected)
    assert os.path.lexists(legacy)
    assert list(home_lock.REGISTRY_PARENT.iterdir()) == []


@pytest.mark.parametrize("kind", ["symlink", "public", "file"])
def test_unsafe_registry_refuses(protected, kind):
    registry = home_lock.REGISTRY_PARENT / f"atc-home-leases-{os.geteuid()}"
    if kind == "symlink":
        target = home_lock.REGISTRY_PARENT / "target"
        target.mkdir(mode=0o700)
        registry.symlink_to(target)
    elif kind == "public":
        registry.mkdir(mode=0o755)
    else:
        registry.write_bytes(b"not a directory")
    with pytest.raises(ValueError, match="registry_invalid"):
        HomeLease(protected)


@pytest.mark.parametrize("kind", ["symlink", "hardlink"])
def test_registry_lock_nofollow_single_link(protected, kind):
    path = home_lock.lock_path(protected, create=True)
    target = home_lock.REGISTRY_PARENT / "target"
    target.write_bytes(b"preserved")
    if kind == "symlink":
        path.symlink_to(target)
    else:
        os.link(target, path)
    with pytest.raises((OSError, ValueError)):
        HomeLease(protected)
    assert target.read_bytes() == b"preserved"


def test_inherited_registry_fd_and_inode_checks(protected):
    from atc.backup.destination_construction import retained

    lease = HomeLease(protected)
    marker = protected / ".atc/maintenance-intent.json"
    marker.parent.mkdir()
    marker.write_text(json.dumps({"purpose": "signed_update", "candidate_generation": 2}))
    try:
        retained(protected, lease.fd)
        replacement = HomeLease.inherited_replacement(protected, os.dup(lease.fd), 2)
        try:
            replacement.validate_replacement()
            wrong = os.open(home_lock.REGISTRY_PARENT / "wrong", os.O_CREAT | os.O_RDWR, 0o600)
            try:
                with pytest.raises(ValueError, match="lease_mismatch"):
                    HomeLease.inherited_replacement(protected, wrong, 2)
            finally:
                os.close(wrong)
        finally:
            replacement.close()
    finally:
        lease.close()
    assert marker.is_file()
    with pytest.raises(ValueError, match="maintenance_intent_unresolved"):
        HomeLease(protected)
    assert marker.is_file()


def test_writable_parent_retains_legacy_namespace_and_old_owner(tmp_path):
    legacy = tmp_path.parent / (".atc-backend-" + tmp_path.name + ".lock")
    assert home_lock.lock_path(tmp_path) == legacy
    fd = os.open(legacy, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            HomeLease(tmp_path)
    finally:
        os.close(fd)
    HomeLease(tmp_path).close()


def test_writable_parent_permission_error_never_falls_back(tmp_path, monkeypatch):
    legacy = home_lock.lock_path(tmp_path)
    original = os.open

    def denied(path, *args, **kwargs):
        if path == legacy:
            raise PermissionError("legacy denied")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", denied)
    with pytest.raises(PermissionError, match="legacy denied"):
        HomeLease(tmp_path)
