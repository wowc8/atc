"""PR371 wire contract consumed by the native adapter, with no real resources."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from atc.core.home_ownership import HomeLease, own_app


@pytest.mark.parametrize(
    "rows,work", [([], "idle"), ([("working", None)], "active"), ([("idle", "%1")], "unknown")]
)
def test_native_discovery_fence_status_contract(tmp_path, monkeypatch, rows, work):
    token = "fixture-private-native-capability-32-characters"
    monkeypatch.setenv("ATC_MAINTENANCE_TOKEN", token)

    @asynccontextmanager
    async def lifespan(app):
        cursor = AsyncMock()
        cursor.fetchall.return_value = rows
        app.state.db = SimpleNamespace(execute=AsyncMock(return_value=cursor))
        yield

    app = FastAPI(lifespan=lifespan)
    lease = HomeLease(tmp_path)
    own_app(app, lease, mode="normal")
    with TestClient(app) as client:
        discovered = client.get("/api/readiness")
        assert discovered.status_code == 503  # discovery alone is NOT readiness
        identity = discovered.json()
        query = {key: identity[key] for key in ("instance_id", "generation")}
        assert all(len(value) == 36 for value in query.values())
        headers = {"Authorization": "Bearer " + token}
        assert (
            client.get("/api/maintenance/status", params=query, headers=headers).status_code == 409
        )
        assert client.post("/api/maintenance/fence", params=query).status_code == 403
        expected = {
            "protocol_version": 1,
            **query,
            "admission_fenced": True,
            "inflight": 0,
            "work": work,
            "agents_paused": False,
            "activation_allowed": False,
        }
        for method, path in (("POST", "fence"), ("GET", "status"), ("POST", "fence")):
            response = client.request(
                method, "/api/maintenance/" + path, params=query, headers=headers
            )
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-store"
            assert response.json() == expected
            assert token not in response.text
        stale = {**query, "generation": "00000000-0000-4000-8000-000000000000"}
        assert (
            client.get("/api/maintenance/status", params=stale, headers=headers).status_code == 409
        )
    assert lease.fd == -1


def test_empty_native_capability_keeps_backend_maintenance_unavailable(tmp_path, monkeypatch):
    """Desktop clears inherited tokens while its owned transport is unavailable."""
    monkeypatch.setenv("ATC_MAINTENANCE_TOKEN", "")
    app = FastAPI()
    lease = HomeLease(tmp_path)
    own_app(app, lease, mode="normal")
    with TestClient(app) as client:
        identity = client.get("/api/readiness").json()
        query = {key: identity[key] for key in ("instance_id", "generation")}
        for method, endpoint in (("POST", "fence"), ("GET", "status")):
            response = client.request(
                method, "/api/maintenance/" + endpoint, params=query,
                headers={"Authorization": "Bearer inherited-operator-token-not-authorized"},
            )
            assert response.status_code == 503
    assert lease.fd == -1
