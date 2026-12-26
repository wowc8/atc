"""Restricted replacement admission; ordinary intent refusal remains unconditional."""
import json
import os
from contextlib import suppress
from unittest.mock import Mock

import pytest

from atc.api import app as module
from atc.backup.review import review_home
from atc.core.home_ownership import HomeLease


@pytest.fixture
def replacement(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ATC_HOME", str(tmp_path))
    owner = HomeLease(tmp_path)
    marker = tmp_path / ".atc/maintenance-intent.json"
    marker.parent.mkdir()
    marker.write_text(json.dumps({"purpose": "signed_update", "candidate_generation": 2}))
    fd = os.dup(owner.fd)
    monkeypatch.setenv("ATC_REPLACEMENT_LEASE", str(fd))
    monkeypatch.setenv("ATC_REPLACEMENT_GENERATION", "2")
    yield tmp_path, marker, fd
    with suppress(OSError):
        if os.fstat(fd).st_ino == os.fstat(owner.fd).st_ino:
            os.close(fd)
    owner.close()


def test_ordinary_review_never_uses_replacement_environment(replacement):
    with pytest.raises(ValueError, match="maintenance_recovery_required"):
        review_home()


def test_authenticated_factory_reaches_settings_fenced(replacement, monkeypatch):
    from atc.config import Settings

    home, marker, _ = replacement
    before = marker.read_bytes()
    monkeypatch.setattr(module, "load_settings", Mock(return_value=Settings()))
    monkeypatch.setattr(module, "init_sentry", Mock())
    app = module.create_app()
    try:
        assert app.state.home_lease.home == home.resolve()
        assert app.state.maintenance.fenced
        assert app.state.replacement_pending
        assert marker.read_bytes() == before
    finally:
        app.state.home_lease.close()


@pytest.mark.parametrize(
    "fault", ["stale", "wrong_fd", "unrelated_home", "review", "cleanup", "symlink", "boolean"]
)
def test_invalid_replacement_refused_before_settings(replacement, monkeypatch, fault):
    home, marker, _ = replacement
    if fault == "stale":
        monkeypatch.setenv("ATC_REPLACEMENT_GENERATION", "3")
    elif fault == "wrong_fd":
        monkeypatch.setenv("ATC_REPLACEMENT_LEASE", "999999")
    elif fault == "unrelated_home":
        other = home / "other"
        other.mkdir()
        monkeypatch.setenv("HOME", str(other))
        (other / ".atc").mkdir()
        (other / ".atc/maintenance-intent.json").write_text("unrelated")
    elif fault == "review":
        (home / ".atc-review.json").write_text("{}")
    elif fault == "symlink":
        target = home / "intent-copy"
        marker.rename(target)
        marker.symlink_to(target)
    elif fault == "boolean":
        marker.write_text('{"purpose":"signed_update","candidate_generation":true}')
        monkeypatch.setenv("ATC_REPLACEMENT_GENERATION", "1")
    else:
        (home / ".atc/maintenance-intent.cleanup-pending").write_text("blocked")
    settings = Mock(side_effect=AssertionError("settings must not load"))
    monkeypatch.setattr(module, "load_settings", settings)
    with pytest.raises((ValueError, OSError)):
        module.create_app()
    settings.assert_not_called()
    assert marker.exists()


def test_unlocked_canonical_fd_is_not_inherited(tmp_path):
    owner = HomeLease(tmp_path)
    fd = os.dup(owner.fd)
    import fcntl

    fcntl.flock(owner.fd, fcntl.LOCK_UN)
    try:
        with pytest.raises(ValueError, match="replacement_lease_not_retained"):
            HomeLease.inherited_replacement(tmp_path, fd, 2)
    finally:
        os.close(fd)
        owner.close()
