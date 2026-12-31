"""Combined production ownership/admission seam, with disposable homes only."""

import os
from contextlib import asynccontextmanager
from unittest.mock import Mock

import pytest
from fastapi import FastAPI

from atc.core import maintenance, owned_transport
from atc.core.home_ownership import HomeLease, own_app
from atc.core.maintenance_lifecycle import install


@pytest.mark.asyncio
async def test_one_identity_and_shutdown_revokes_readiness_before_resources(monkeypatch, tmp_path):
    lease = HomeLease(tmp_path)
    observations = []

    @asynccontextmanager
    async def resources(app):
        yield
        observations.append((lease.ready, lease.fd >= 0, app.state.maintenance.fenced))

    monkeypatch.setattr(owned_transport, "start", lambda app, gate: None)
    app = own_app(install(FastAPI(lifespan=resources)), lease, mode="normal")
    gate = app.state.maintenance
    assert (gate.instance_id, gate.generation) == (lease.instance_id, lease.generation)
    async with app.router.lifespan_context(app):
        assert lease.ready
        assert maintenance.active is gate
        with pytest.raises(BlockingIOError):
            HomeLease(tmp_path)
    assert observations == [(False, True, True)]
    assert lease.fd == -1
    assert maintenance.active is None
    replacement = HomeLease(tmp_path)
    assert replacement.generation != gate.generation
    replacement.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["startup", "shutdown"])
async def test_combined_failure_retains_same_fenced_lease(monkeypatch, tmp_path, failure):
    lease = HomeLease(tmp_path)

    @asynccontextmanager
    async def resources(app):
        if failure == "startup":
            raise RuntimeError("injected-startup")
        yield
        raise RuntimeError("injected-shutdown")

    monkeypatch.setattr(owned_transport, "start", lambda app, gate: None)
    app = own_app(install(FastAPI(lifespan=resources)), lease, mode="normal")
    gate = app.state.maintenance
    try:
        with pytest.raises(RuntimeError, match="injected"):
            async with app.router.lifespan_context(app):
                pass
        assert not lease.ready
        assert gate.fenced
        assert maintenance.active is gate
        assert gate.generation == lease.generation
        with pytest.raises(BlockingIOError):
            HomeLease(tmp_path)
    finally:
        # Synthetic resources own no handles/tasks; never force-release production.
        lease.close()
        if maintenance.active is gate:
            maintenance.active = None


@pytest.mark.parametrize("kind", ["file", "directory", "dangling"])
def test_unresolved_native_intent_blocks_app_factory_before_settings(monkeypatch, tmp_path, kind):
    from atc.api import app as module

    monkeypatch.setenv("ATC_HOME", str(tmp_path))
    marker = tmp_path / ".atc" / "maintenance-intent.json"
    marker.parent.mkdir()
    if kind == "file":
        marker.write_bytes(b"corrupt")
    elif kind == "directory":
        marker.mkdir()
    else:
        marker.symlink_to(tmp_path / "missing")
    calls = []
    monkeypatch.setattr(module, "load_settings", lambda *args: calls.append("settings"))
    before = marker.lstat()
    # The universal pre-settings gate now refuses before HomeLease is constructed.
    with pytest.raises(ValueError, match="maintenance_recovery_required"):
        module.create_app()
    assert calls == []
    assert marker.lstat() == before

    # Independently preserve the deeper ownership refusal and descriptor cleanup.
    close = Mock(wraps=os.close)
    with monkeypatch.context() as probe:
        probe.setattr(os, "close", close)
        with pytest.raises(ValueError, match="maintenance_intent_unresolved"):
            HomeLease(tmp_path)
    close.assert_called_once()
    with pytest.raises(OSError):
        os.fstat(close.call_args.args[0])
    assert marker.lstat() == before
    # Failed startup released only its own descriptor; unresolved intent remains.
    marker.unlink() if kind != "directory" else marker.rmdir()
    lease = HomeLease(tmp_path)
    lease.close()
