"""Reboot-gated reconciliation uses disposable homes, never historical exit guesses."""

from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path

import pytest

from atc.core import startup_reconciliation as recovery
from atc.core.home_lock import lock_path
from atc.core.home_ownership import HomeLease

MARKER = {
    "activation_allowed": False,
    "candidate_generation": 1,
    "checkpoint": "unavailable",
    "current_generation": 1,
    "phase": "intent",
    "protocol_version": 1,
    "purpose": "runtime_death",
    "rollback_generation": 1,
}


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path.resolve() / "Madison"
    home.mkdir()
    (home / ".atc").mkdir(mode=0o700)
    marker = home / ".atc/maintenance-intent.json"
    marker.write_text(json.dumps(MARKER))
    marker.chmod(0o600)
    monkeypatch.setattr(recovery, "_host_boot", lambda: ("machine", "boot-before"))
    return home


def test_exact_legacy_marker_needs_arm_then_new_boot(home, monkeypatch):
    original = (home / ".atc/maintenance-intent.json").read_bytes()
    with pytest.raises(ValueError, match="maintenance_intent_unresolved"):
        HomeLease(home)
    with pytest.raises(FileNotFoundError):
        recovery.reconcile(home, confirmed=True)
    recovery.arm(home, confirmed=True)
    with pytest.raises(ValueError, match="reboot_required"):
        recovery.reconcile(home, confirmed=True)
    assert (home / ".atc/maintenance-intent.json").read_bytes() == original
    monkeypatch.setattr(recovery, "_host_boot", lambda: ("machine", "boot-after"))
    result = recovery.reconcile(home, confirmed=True)
    assert result == {"agents_paused": True, "auto_resume": False, "reconciled": True}
    assert not (home / ".atc/maintenance-intent.json").exists()
    assert (home / ".atc" / recovery.ARCHIVE).read_bytes() == original
    assert recovery.paused_policy(home)
    with pytest.raises(ValueError):
        recovery.reconcile(home, confirmed=True)
    lease = HomeLease(home)
    lease.close()


@pytest.mark.parametrize("action", ["arm", "reconcile"])
def test_no_consent_is_no_mutation(home, action):
    before = {p.name: p.read_bytes() for p in (home / ".atc").iterdir()}
    with pytest.raises(ValueError, match="confirmation_required"):
        getattr(recovery, action)(home, confirmed=False)
    assert {p.name: p.read_bytes() for p in (home / ".atc").iterdir()} == before


@pytest.mark.parametrize("change", ["marker", "host", "cleanup", "symlink", "history"])
def test_uncertainty_retains_blocker(home, monkeypatch, change):
    recovery.arm(home, confirmed=True)
    monkeypatch.setattr(recovery, "_host_boot", lambda: ("machine", "boot-after"))
    marker = home / ".atc/maintenance-intent.json"
    if change == "marker":
        marker.write_text(json.dumps({**MARKER, "current_generation": 2}))
    elif change == "host":
        monkeypatch.setattr(recovery, "_host_boot", lambda: ("different-machine", "boot-after"))
    elif change == "cleanup":
        (home / ".atc/maintenance-intent.cleanup-pending").touch()
    elif change == "symlink":
        saved = home / "original"
        marker.rename(saved)
        marker.symlink_to(saved)
    else:
        (home / ".atc/transaction-state.json").write_text("{}")
    with pytest.raises((ValueError, OSError)):
        recovery.reconcile(home, confirmed=True)
    assert os.path.lexists(marker)


@pytest.mark.parametrize("purpose", ["signed_update", "restore_activation", "normal_quit", "other"])
def test_other_intents_never_reconciled(home, purpose):
    (home / ".atc/maintenance-intent.json").write_text(json.dumps({**MARKER, "purpose": purpose}))
    with pytest.raises(ValueError, match="unsupported_intent"):
        recovery.arm(home, confirmed=True)


@pytest.mark.parametrize("action", ["arm", "reconcile"])
def test_live_canonical_owner_refuses(home, monkeypatch, action):
    if action == "reconcile":
        recovery.arm(home, confirmed=True)
        monkeypatch.setattr(recovery, "_host_boot", lambda: ("machine", "boot-after"))
    fd = os.open(lock_path(home, create=True), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            getattr(recovery, action)(home, confirmed=True)
        assert (home / ".atc/maintenance-intent.json").is_file()
    finally:
        os.close(fd)


def test_cleanup_failure_leaves_second_blocker_and_pause(home, monkeypatch):
    recovery.arm(home, confirmed=True)
    monkeypatch.setattr(recovery, "_host_boot", lambda: ("machine", "boot-after"))
    unlink = Path.unlink

    def fail_intent(path, *args, **kwargs):
        if path.name == "maintenance-intent.json":
            raise OSError("injected unlink failure")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_intent)
    with pytest.raises(OSError):
        recovery.reconcile(home, confirmed=True)
    assert recovery.paused_policy(home)
    assert (home / ".atc/maintenance-intent.cleanup-pending").exists()
    with pytest.raises(ValueError, match="maintenance_intent_unresolved"):
        HomeLease(home)


@pytest.mark.parametrize("stage", ["archive", "policy", "guard", "sync", "guard_unlink"])
def test_publication_failures_always_retain_startup_blocker(home, monkeypatch, stage):
    recovery.arm(home, confirmed=True)
    monkeypatch.setattr(recovery, "_host_boot", lambda: ("machine", "boot-after"))
    real_write, real_sync, real_unlink = recovery._write, recovery._sync, Path.unlink
    names = {"archive": recovery.ARCHIVE, "policy": recovery.POLICY, "guard": recovery.GUARD}

    def failing_write(path, data):
        if path.name == names.get(stage):
            raise OSError("injected publication failure")
        real_write(path, data)

    def failing_sync(directory):
        if stage == "sync" and not (directory / recovery.MARKER).exists():
            raise OSError("injected post-marker sync failure")
        real_sync(directory)

    def failing_unlink(path, *args, **kwargs):
        if stage == "guard_unlink" and path.name == recovery.GUARD:
            raise OSError("injected final unlink failure")
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(recovery, "_write", failing_write)
    monkeypatch.setattr(recovery, "_sync", failing_sync)
    monkeypatch.setattr(Path, "unlink", failing_unlink)
    with pytest.raises(OSError):
        recovery.reconcile(home, confirmed=True)
    assert any((home / ".atc" / name).exists() for name in (recovery.MARKER, recovery.GUARD))
    with pytest.raises(ValueError, match="maintenance_intent_unresolved"):
        HomeLease(home)


@pytest.mark.parametrize("field", ["protocol_version", "current_generation", "activation_allowed"])
def test_intent_types_are_exact(home, field):
    value = 0 if field == "activation_allowed" else True
    (home / ".atc" / recovery.MARKER).write_text(json.dumps({**MARKER, field: value}))
    with pytest.raises(ValueError, match="unsupported_intent"):
        recovery.arm(home, confirmed=True)
    assert not (home / ".atc" / recovery.ARM).exists()


def test_os_evidence_failure_never_clears_marker(home, monkeypatch):
    def unavailable():
        raise OSError("injected OS query failure")

    monkeypatch.setattr(recovery, "_host_boot", unavailable)
    with pytest.raises(OSError):
        recovery.arm(home, confirmed=True)
    assert (home / ".atc" / recovery.MARKER).is_file()
    assert not (home / ".atc" / recovery.ARM).exists()
