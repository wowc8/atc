"""Disposable contract fixtures; no backend lifespan or provider processes."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from atc.core.maintenance import Admission, MaintenanceRefused, runtime_admission


def test_generation_and_sticky_fence():
    gate = Admission("instance", "generation")
    with pytest.raises(MaintenanceRefused):
        gate.fence("instance", "stale")
    assert not gate.fenced
    gate.fence("instance", "generation")
    gate.fence("instance", "generation")
    with pytest.raises(MaintenanceRefused), gate.enter():
        pass
    assert gate.fenced


@pytest.mark.asyncio
async def test_inflight_drains_without_cancellation():
    gate = Admission("i", "g")
    entered = asyncio.Event()
    finish = asyncio.Event()

    @runtime_admission
    async def operation():
        entered.set()
        await finish.wait()
        return "finished"

    from atc.core import maintenance

    old = maintenance.active
    maintenance.active = gate
    try:
        task = asyncio.create_task(operation())
        await entered.wait()
        gate.fence("i", "g")
        assert gate.inflight == 1
        with pytest.raises(MaintenanceRefused):
            await operation()
        finish.set()
        assert await task == "finished"
        assert gate.inflight == 0
    finally:
        maintenance.active = old


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rows,expected",
    [
        ([], "idle"),
        ([("working", None)], "active"),
        ([("idle", "%1")], "unknown"),
        ([("error", None)], "idle"),
        ([("new-status", None)], "unknown"),
    ],
)
async def test_conservative_inventory(rows, expected):
    gate = Admission("i", "g")
    gate.fence("i", "g")
    cursor = AsyncMock()
    cursor.fetchall.return_value = rows
    db = SimpleNamespace(execute=AsyncMock(return_value=cursor))
    assert (await gate.drain(db))["work"] == expected


@pytest.mark.asyncio
async def test_unknown_and_unfenced_never_idle():
    gate = Admission("i", "g")
    with pytest.raises(MaintenanceRefused):
        await gate.drain(None)
    gate.fence("i", "g")
    assert (await gate.drain(None))["work"] == "unknown"
    db = SimpleNamespace(execute=AsyncMock(side_effect=RuntimeError("offline")))
    assert (await gate.drain(db))["work"] == "unknown"


@pytest.mark.asyncio
async def test_real_runtime_frontdoors_refuse_before_provider(monkeypatch):
    from atc.core import maintenance
    from atc.runtime.service import RuntimeService

    gate = Admission("i", "g")
    gate.fence("i", "g")
    monkeypatch.setattr(maintenance, "active", gate)
    service = RuntimeService()
    monkeypatch.setattr(service, "get_provider", lambda *a: pytest.fail("provider reached"))
    monkeypatch.setattr(
        service, "_get_provider_runtime", lambda *a: pytest.fail("provider reached")
    )
    for name in (
        "prepare_workspace",
        "start_tower",
        "start_leader",
        "start_ace",
        "spawn_existing_session",
        "restore_session",
    ):
        with pytest.raises(MaintenanceRefused):
            await getattr(service, name)(None)
    for name in ("send_instruction", "assign_task_to_ace", "submit_pending_prompt"):
        with pytest.raises(MaintenanceRefused):
            await getattr(service, name)(None, None)


def test_owned_transport_fences_real_routes(tmp_path, monkeypatch):
    from contextlib import asynccontextmanager

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from atc.core.home_ownership import HomeLease, own_app

    monkeypatch.setenv("ATC_MAINTENANCE_TOKEN", "x" * 32)

    @asynccontextmanager
    async def lifespan(app):
        yield

    app = FastAPI(lifespan=lifespan)
    effects = []

    @app.post("/mutate")
    async def mutate():
        effects.append("write")
        return {}

    lease = HomeLease(tmp_path)
    own_app(app, lease, mode="normal")
    query = {"instance_id": lease.instance_id, "generation": lease.generation}
    headers = {"Authorization": "Bearer " + "x" * 32}
    with TestClient(app) as client:
        assert client.post("/api/maintenance/fence", params=query).status_code == 403
        assert not app.state.maintenance.fenced
        stale = {**query, "generation": "stale"}
        assert (
            client.post("/api/maintenance/fence", params=stale, headers=headers).status_code == 409
        )
        assert client.post("/mutate").status_code == 200
        response = client.post("/api/maintenance/fence", params=query, headers=headers)
        assert response.status_code == 200
        assert response.json()["work"] == "unknown"
        assert response.json()["generation"] == lease.generation
        assert client.post("/mutate").status_code == 503
        assert effects == ["write"]
        assert (
            client.post("/api/maintenance/fence", params=query, headers=headers).status_code == 200
        )
        assert (
            client.get("/api/maintenance/status", params=query, headers=headers).status_code == 200
        )
    assert lease.fd == -1
