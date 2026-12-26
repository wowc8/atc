"""Failure injection for every durability barrier in the offline writer."""

from __future__ import annotations

from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from atc.api import app as app_module
from atc.backup import staging
from tests.unit import test_backup_staging as fixtures

artifact = fixtures.artifact
approval = fixtures.approval


@pytest.mark.parametrize("barrier", range(1, 16))
async def test_each_fsync_failure_never_enters_normal_startup(artifact, monkeypatch, barrier):
    source, archive, parent = artifact
    before = source.read_bytes(), archive.read_bytes()
    approved = approval(archive)
    real = staging.os.fsync
    calls = 0

    def fail_once(fd):
        nonlocal calls
        calls += 1
        if calls == barrier:
            raise OSError("injected durability failure")
        real(fd)

    monkeypatch.setattr(staging.os, "fsync", fail_once)
    with pytest.raises(OSError, match="durability failure"):
        staging.stage_new_home(archive, approved, parent, "failed")
    monkeypatch.setattr(staging.os, "fsync", real)
    monkeypatch.setenv("ATC_HOME", str(parent / "failed"))
    forbidden = Mock(side_effect=AssertionError("normal settings/runtime"))
    monkeypatch.setattr(app_module, "load_settings", forbidden)
    try:
        app = app_module.create_app()
    except ValueError:
        pass
    else:
        with TestClient(app) as client:
            assert client.get("/api/health").json()["mode"] == "review"
    forbidden.assert_not_called()
    assert (source.read_bytes(), archive.read_bytes()) == before


async def test_racing_database_symlink_cannot_be_overwritten(artifact, monkeypatch):
    _, archive, parent = artifact
    approved = approval(archive)
    sentinel = parent / "sentinel"
    sentinel.write_bytes(b"untouched")

    def inject(name):
        if name == "home_created":
            (parent / "failed" / "atc.db").symlink_to(sentinel)

    monkeypatch.setattr(staging, "_boundary", inject)
    with pytest.raises(FileExistsError):
        staging.stage_new_home(archive, approved, parent, "failed")
    assert sentinel.read_bytes() == b"untouched"
    monkeypatch.setenv("ATC_HOME", str(parent / "failed"))
    with pytest.raises(ValueError, match="Incomplete"):
        app_module.main()
