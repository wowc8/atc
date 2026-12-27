"""Paused recovery overrides enabled automatic startup, not explicit manual Start."""

import hashlib
import json
import sqlite3
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from atc.api.app import create_app
from atc.backup.fresh_recovery import paused_policy, prepare_fresh_source
from atc.config import Settings
from tests.fixtures.fresh_recovery_fixture import provision


async def test_enabled_auto_start_remains_paused_across_normal_lifespans(tmp_path, monkeypatch):
    source, _ = await provision(tmp_path)
    saved = source / ".atc/native-checkpoint"
    with sqlite3.connect(saved / "database") as db:
        db.execute(
            "INSERT INTO projects(id,name,created_at,updated_at) "
            "VALUES('retained','Recovered project','now','now')"
        )
    data = (saved / "database").read_bytes()
    manifest = json.loads((saved / "complete.json").read_bytes())
    manifest["entries"][0].update(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
    (saved / "complete.json").write_text(json.dumps(manifest))
    output = tmp_path / "fresh"
    prepare_fresh_source(source, output, "operation", "transaction", confirmed=True)
    monkeypatch.setenv("HOME", str(output))
    monkeypatch.setenv("ATC_HOME", str(output))
    smoke = AsyncMock(side_effect=AssertionError("paused smoke startup"))
    reconnect = AsyncMock(side_effect=AssertionError("paused reconnect"))
    start = AsyncMock(return_value="synthetic-manual-session")
    monkeypatch.setattr("atc.core.health.run_startup_smoke_test", smoke)
    monkeypatch.setattr("atc.session.reconnect.reconnect_all", reconnect)
    monkeypatch.setattr("atc.tower.controller.TowerController.start_session", start)
    for _ in range(2):
        app = create_app(
            Settings(
                database={"path": str(output / "atc.db")},
                tower={"enabled": True, "auto_start": True},
            )
        )
        try:
            with TestClient(app) as client:
                assert app.state.agents_paused is True
                assert client.get("/api/health").status_code == 200
                status = client.get("/api/tower/status")
                assert status.status_code == 200
                assert status.json()["state"] == "idle"
                assert status.json()["active_projects"] == 1
                assert status.json()["total_sessions"] == 0
                assert status.json()["auto_start_allowed"] is False
                start.assert_not_awaited()
                # The explicit user action remains available; no provider is spawned.
                response = client.post("/api/tower/start", json={})
                assert response.status_code == 200
                assert response.json()["session_id"] == "synthetic-manual-session"
                start.assert_awaited_once_with(None)
                start.reset_mock()
                assert app.state.agents_paused is True
                assert client.get("/api/tower/status").json()["auto_start_allowed"] is False
            assert paused_policy(output)
        finally:
            app.state.home_lease.close()
    smoke.assert_not_awaited()
    reconnect.assert_not_awaited()
