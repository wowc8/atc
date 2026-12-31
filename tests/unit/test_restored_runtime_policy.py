"""Populated private construction/gate checks without starting a server or transport."""

import os
from pathlib import Path

import aiosqlite
import pytest

from tests.unit.restored_source_binding import trusted_source
from tests.unit.test_restored_generation import prepared

pytest_plugins = ["tests.unit.test_portable_restore", "tests.unit.test_recovery_wizard"]


async def test_populated_bound_factory_inventory_and_fence(
    source, disposable_home, monkeypatch, tmp_path
):
    from atc.backup.restored_generation import materialize_generation
    from atc.backup.restored_runtime import authorized, create_app
    from atc.core.home_ownership import HomeLease
    from atc.core.maintenance import Admission, MaintenanceRefused

    home, record = await prepared(source)
    receipt = materialize_generation(home, record["transaction_id"])
    candidate = Path(receipt["home"])
    retained = HomeLease(candidate)
    monkeypatch.setenv("ATC_HOME", str(candidate))
    monkeypatch.setenv("ATC_REPLACEMENT_LEASE", str(os.dup(retained.fd)))
    monkeypatch.setenv("ATC_REPLACEMENT_GENERATION", "2")
    monkeypatch.setenv("ATC_RESTORED_TRANSACTION", receipt["transaction_id"])
    app = None
    with trusted_source(monkeypatch, tmp_path / "live-source", receipt):
        try:
            app = create_app()
            assert not authorized(candidate)
            assert app.state.restored_construction.home == tmp_path / "live-source"
            assert app.state.replacement_pending is True
            assert app.state.home_lease.ready is False
            assert app.state.home_lease.instance_id == receipt["identity"]["instance_id"]
            assert app.state.home_lease.generation == receipt["identity"]["generation"]
            gate = app.state.maintenance
            async with aiosqlite.connect(candidate / "atc.db") as db:
                assert (await gate.drain(db))["work"] == "idle"
                # The very same retained rows are NOT idle in an ordinary source gate.
                source_gate = Admission(gate.instance_id, gate.generation)
                source_gate.fence(source_gate.instance_id, source_gate.generation)
                assert (await source_gate.drain(db))["work"] == "unknown"
                gate.inflight = 1
                assert (await gate.drain(db))["work"] == "active"
                gate.inflight = 0
                await db.execute("UPDATE sessions SET tmux_pane='%999'")
                assert (await gate.drain(db))["work"] == "unknown"
                await db.execute("UPDATE sessions SET tmux_pane=NULL,status='working'")
                assert (await gate.drain(db))["work"] == "active"
                await db.rollback()
                gate.generation = "wrong"
                assert (await gate.drain(db))["work"] == "unknown"
                gate.generation = receipt["identity"]["generation"]
                with pytest.raises(MaintenanceRefused), gate.enter():
                    pass
                app.state.home_lease.close()
                assert (await gate.drain(db))["work"] == "unknown"
        finally:
            if app is not None:
                app.state.home_lease.close()
            retained.close()


async def test_private_factory_without_binding_refuses_before_settings(
    source, disposable_home, monkeypatch
):
    from unittest.mock import Mock

    from atc.backup.restored_generation import materialize_generation
    from atc.backup.restored_runtime import create_app
    from atc.core.home_ownership import HomeLease

    home, record = await prepared(source)
    receipt = materialize_generation(home, record["transaction_id"])
    candidate = Path(receipt["home"])
    retained = HomeLease(candidate)
    monkeypatch.setenv("ATC_HOME", str(candidate))
    monkeypatch.setenv("ATC_REPLACEMENT_LEASE", str(os.dup(retained.fd)))
    monkeypatch.setenv("ATC_REPLACEMENT_GENERATION", "2")
    monkeypatch.setenv("ATC_RESTORED_TRANSACTION", receipt["transaction_id"])
    for key in ("HOME", "LEASE", "CHECKPOINT", "MANIFEST"):
        monkeypatch.delenv("ATC_RESTORED_SOURCE_" + key, raising=False)
    settings = Mock(side_effect=AssertionError("settings must not load"))
    resources = Mock(side_effect=AssertionError("resources must not construct"))
    monkeypatch.setattr("atc.api.app.load_settings", settings)
    monkeypatch.setattr("atc.api.app._create_app", resources)
    try:
        with pytest.raises(ValueError, match="local_policy_binding"):
            create_app()
        settings.assert_not_called()
        resources.assert_not_called()
    finally:
        retained.close()
    reacquired = HomeLease(candidate)
    reacquired.close()
