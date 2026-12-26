"""Synthetic closed homes only: never start a production runtime."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from atc.api import app as app_module
from atc.backup.review import MARKER
from atc.config import Settings
from atc.state.db import run_migrations


@pytest.fixture
async def home(tmp_path, monkeypatch):
    await run_migrations(str(tmp_path / "atc.db"))
    with closing(sqlite3.connect(tmp_path / "atc.db")) as conn, conn:
        conn.execute(
            "INSERT INTO projects(id,name,repo_path,created_at,updated_at) "
            "VALUES('p','Recovered','/source/repository','now','now')"
        )
        conn.execute(
            "INSERT INTO sessions(id,project_id,session_type,name,status,tmux_session,"
            "tmux_pane,created_at,updated_at) VALUES('source-session','p','tower','Source',"
            "'idle','source-tmux','%987','now','now')"
        )
        conn.execute(
            "INSERT INTO tower_memory(id,key,value,embedding,created_at,updated_at) "
            "VALUES('m','key','retained',x'0001ff','now','now')"
        )
        conn.execute(
            "INSERT INTO context_entries(id,scope,key,entry_type,value,position,"
            "updated_by,created_at,updated_at) "
            "VALUES('c','global','key','file','/source/private',0,'test','now','now')"
        )
    (tmp_path / MARKER).write_text(
        json.dumps(
            {
                "version": 1,
                "mode": "review",
                "instance_id": str(uuid4()),
                "generation": str(uuid4()),
            }
        )
    )
    (tmp_path / "config.yaml").write_text("malformed: [source settings must not load")
    monkeypatch.setenv("ATC_HOME", str(tmp_path))
    return tmp_path


def snapshot(home):
    return {p.name: p.read_bytes() for p in home.iterdir() if p.is_file()}


async def test_review_zero_runtime_persistent_identity_inventory(home, monkeypatch):
    before = snapshot(home)
    forbidden = Mock(side_effect=AssertionError("runtime/config must not be called"))
    for target in (
        "load_settings",
        "init_sentry",
        "lifespan",
        "run_migrations",
        "EventBus",
        "WsHub",
        "PtyStreamPool",
    ):
        monkeypatch.setattr(app_module, target, forbidden)
    monkeypatch.setattr("subprocess.Popen", forbidden)
    monkeypatch.setattr("asyncio.create_subprocess_exec", forbidden)
    monkeypatch.setattr("asyncio.create_subprocess_shell", forbidden)
    identities = []
    for _ in range(2):
        with TestClient(app_module.create_app()) as client:
            report = client.get("/api/review").json()
            identities.append(report["health"])
            assert report["health"]["mode"] == "review"
            assert report["health"]["runtime_enabled"] is False
            readiness = client.get("/api/readiness")
            assert readiness.status_code == 503
            owner = readiness.json()
            query = {k: owner[k] for k in ("instance_id", "generation")}
            assert client.get("/api/readiness", params=query).json()["ready"] is True
            assert owner["runtime_enabled"] is False
            assert report["tables"]["tower_memory"]["row_count"] == 1
            assert report["projects"][0]["repository_availability"] == "not_checked"
            assert report["context"][0]["availability"] == "external_not_checked"
            policy = json.loads(Path("src/atc/backup/inspection_schema_v1.json").read_text())
            assert set(report["tables"]) == set(policy["tables"])
            assert client.get("/api/health").json() == report["health"]
            assert "Recovery review mode" in client.get("/").text
    assert identities[0]["instance_id"] == identities[1]["instance_id"]
    assert identities[0]["generation"] == identities[1]["generation"]
    assert identities[0]["boot_id"] != identities[1]["boot_id"]
    forbidden.assert_not_called()
    assert snapshot(home) == before


async def test_every_normal_route_and_method_denied_and_ws_closed(home, monkeypatch):
    # Construct (but never start) normal app to enumerate its entire route surface.
    monkeypatch.delenv("ATC_HOME")
    monkeypatch.setattr(app_module, "init_sentry", Mock())
    normal = app_module._create_app(Settings())
    paths = set(normal.openapi()["paths"]) | {
        "/ws",
        "/docs",
        "/openapi.json",
        "/api/review",
        "/api/review/activate",
        "/api/settings/recovery",
        "/unknown",
        "/",
        "/api/health",
    }
    monkeypatch.setenv("ATC_HOME", str(home))
    before = snapshot(home)
    with TestClient(app_module.create_app()) as client:
        for path in paths:
            path = path.replace("{project_id}", "p").replace("{session_id}", "source")
            for method in (
                "GET",
                "POST",
                "PUT",
                "PATCH",
                "DELETE",
                "HEAD",
                "OPTIONS",
                "TRACE",
                "CONNECT",
            ):
                response = client.request(method, path, json={"mode": "normal"})
                allowed = method == "GET" and path in ("/", "/api/health", "/api/review")
                assert response.status_code == (200 if allowed else 403), (method, path)
        for path in ("/ws", "/ws/terminal/source", "/api/review", "/unknown"):
            with pytest.raises(WebSocketDisconnect), client.websocket_connect(path):
                pytest.fail("Review app accepted a WebSocket")
    assert snapshot(home) == before


@pytest.mark.parametrize("value", ["", "{}", "null", '{"mode":"normal"}', "{bad json"])
async def test_malformed_marker_fails_before_settings(home, monkeypatch, value):
    (home / MARKER).write_text(value)
    forbidden = Mock(side_effect=AssertionError("settings read"))
    monkeypatch.setattr(app_module, "load_settings", forbidden)
    with pytest.raises(ValueError):
        app_module.create_app()
    forbidden.assert_not_called()


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE TABLE future_secret(x BLOB)",
        "PRAGMA user_version=999",
        "DELETE FROM schema_migrations",
    ],
)
async def test_unknown_schema_fails_closed_without_data_loss(home, sql):
    with closing(sqlite3.connect(home / "atc.db")) as conn, conn:
        conn.execute(sql)
    before = snapshot(home)
    with (
        pytest.raises(ValueError, match="Unsupported review"),
        TestClient(app_module.create_app()),
    ):
        pytest.fail("Unknown schema started")
    assert snapshot(home) == before


async def test_foreign_key_corruption_fails_closed_without_changing_bytes(home, monkeypatch):
    # A structurally valid SQLite file can still contain dangling relationships.
    # sqlite3 defaults foreign_keys OFF, allowing this synthetic corrupt fixture.
    with closing(sqlite3.connect(home / "atc.db")) as conn, conn:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("UPDATE sessions SET project_id='missing-project'")
        assert conn.execute("PRAGMA quick_check").fetchall() == [("ok",)]
        assert conn.execute("PRAGMA foreign_key_check").fetchall()
    before = snapshot(home)
    forbidden = Mock(side_effect=AssertionError("normal startup must not run"))
    monkeypatch.setattr(app_module, "load_settings", forbidden)
    monkeypatch.setattr(app_module, "lifespan", forbidden)
    for _ in range(2):
        with (
            pytest.raises(ValueError, match="foreign key"),
            TestClient(app_module.create_app()),
        ):
            pytest.fail("Relationally corrupt review database started")
        assert snapshot(home) == before
    forbidden.assert_not_called()


async def test_sidecar_and_marker_symlink_fail_closed(home):
    (home / "atc.db-wal").write_bytes(b"must not ignore")
    with pytest.raises(ValueError, match="checkpointed"), TestClient(app_module.create_app()):
        pass
    (home / "atc.db-wal").unlink()
    (home / MARKER).unlink()
    (home / MARKER).symlink_to(home / "missing-marker")
    with pytest.raises(ValueError, match="marker"):
        app_module.create_app()


async def test_cli_entry_checks_review_before_load_settings(home, monkeypatch):
    forbidden = Mock(side_effect=AssertionError("settings read"))
    monkeypatch.setattr(app_module, "load_settings", forbidden)
    run = Mock()
    monkeypatch.setattr(app_module.uvicorn, "run", run)
    app_module.main()
    forbidden.assert_not_called()
    assert run.call_args.kwargs == {"host": "127.0.0.1", "port": 8420}
