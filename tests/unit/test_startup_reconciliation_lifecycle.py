"""Actual factory/lifespan/SQLite/readiness/Quit after synthetic OS reboot evidence.

No production server/provider/GUI launched. Native marker bytes model the older
shell's retained blocker; OS boot transition is injected, never a shipping option.
"""

from __future__ import annotations

import json
import socket

import pytest
from fastapi.testclient import TestClient

from atc.core import home_ownership
from atc.core import startup_reconciliation as recovery
from atc.core.ordinary_quit import prepare
from tests.unit.test_startup_reconciliation import MARKER


def test_failed_pre_admission_retained_marker_recovery_paused_readiness_quit(tmp_path, monkeypatch):
    from atc.api import app as app_module
    from atc.config import Settings

    home = tmp_path.resolve() / "Madison"
    home.mkdir()
    monkeypatch.setenv("ATC_HOME", str(home))
    monkeypatch.setenv("HOME", str(home))
    settings = Settings(database={"path": str(home / "atc.db")})
    real_open = home_ownership.os.open
    calls = []

    def denied(path, *args, **kwargs):
        if str(path).endswith(".atc-backend-Madison.lock"):
            raise PermissionError("older protected parent lock path")
        return real_open(path, *args, **kwargs)

    # Fail at the actual HomeLease open seam, before settings/resources exist.
    with monkeypatch.context() as scoped:
        scoped.setattr(home_ownership.os, "open", denied)
        scoped.setattr(app_module, "load_settings", lambda *a: calls.append("settings"))
        with pytest.raises(PermissionError):
            app_module.create_app()
    assert calls == []
    assert not (home / "atc.db").exists()
    (home / ".atc").mkdir(mode=0o700)
    marker = home / ".atc/maintenance-intent.json"
    original = json.dumps(MARKER).encode()
    marker.write_bytes(original)
    marker.chmod(0o600)
    with pytest.raises(ValueError, match="maintenance_recovery_required"):
        app_module.create_app(settings)
    assert marker.read_bytes() == original
    monkeypatch.setattr(recovery, "_host_boot", lambda: ("machine", "boot-before"))
    recovery.arm(home, confirmed=True)
    with pytest.raises(ValueError, match="reboot_required"):
        recovery.reconcile(home, confirmed=True)
    monkeypatch.setattr(recovery, "_host_boot", lambda: ("machine", "boot-after"))
    recovery.reconcile(home, confirmed=True)

    # Existing normal lifespan is used, not replaced with a fake resources owner.
    app = app_module.create_app(settings)
    assert app.state.agents_paused is True
    left, right = socket.socketpair()
    right.settimeout(2)
    try:
        with TestClient(app) as client:
            lease = app.state.home_lease
            identity = {"instance_id": lease.instance_id, "generation": lease.generation}
            ready = client.get("/api/readiness", params=identity)
            assert ready.status_code == 200
            assert ready.json()["ready"] is True
            assert app.state.agents_paused is True
            assert app.state.tower_controller.state == "idle"
            app.state.maintenance_shutdown = lambda: None
            assert (
                client.portal.call(
                    lambda: prepare(app, app.state.maintenance, left, leave_work_running=False)
                )
                == "shutdown_requested"
            )
        assert right.recv(1) == b"Q"  # Sent only after actual resource/DB finalizers + lease close.
        assert app.state.home_lease.fd == -1
        assert (home / ".atc" / recovery.ARCHIVE).read_bytes() == original
        assert recovery.paused_policy(home)
        # Durable pause also applies to later cold factory construction.
        cold = app_module.create_app(settings)
        assert cold.state.agents_paused is True
        cold.state.home_lease.close()
    finally:
        left.close()
        right.close()
        app.state.home_lease.close()
