"""Task-local admission regressions; all delivery and cleanup effects are mocked."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from atc.core import maintenance
from atc.core.maintenance import (
    Admission,
    AdmissionMiddleware,
    MaintenanceRefused,
    runtime_admission,
)


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["success", "failure", "cancel"])
async def test_nested_operation_finishes_and_releases(monkeypatch, outcome):
    gate = Admission("i", "g")
    monkeypatch.setattr(maintenance, "active", gate)
    entered, resume = asyncio.Event(), asyncio.Event()

    @runtime_admission
    async def inner():
        assert gate.inflight == 1
        if outcome == "failure":
            raise ValueError("fixture")
        if outcome == "cancel":
            raise asyncio.CancelledError
        return "ok"

    @runtime_admission
    async def outer():
        entered.set()
        await resume.wait()
        return await inner()

    task = asyncio.create_task(outer())
    await entered.wait()
    gate.fence("i", "g")
    resume.set()
    if outcome == "success":
        assert await task == "ok"
    else:
        with pytest.raises(ValueError if outcome == "failure" else asyncio.CancelledError):
            await task
    assert gate.inflight == 0
    assert not gate._owners
    with pytest.raises(MaintenanceRefused):
        await inner()


@pytest.mark.asyncio
@pytest.mark.parametrize("parent_exits", [False, True])
async def test_detached_task_never_inherits_admission(monkeypatch, parent_exits):
    gate = Admission("i", "g")
    monkeypatch.setattr(maintenance, "active", gate)
    resume = asyncio.Event()
    effects = []

    @runtime_admission
    async def mutation():
        effects.append("write")

    async def detached():
        await resume.wait()
        await mutation()

    with gate.enter():
        task = asyncio.create_task(detached())
        gate.fence("i", "g")
        if not parent_exits:
            resume.set()
            with pytest.raises(MaintenanceRefused):
                await task
            assert gate.inflight == 1
    if parent_exits:
        resume.set()
        with pytest.raises(MaintenanceRefused):
            await task
    assert gate.inflight == 0
    assert effects == []


@pytest.mark.asyncio
async def test_socket_lifetime_does_not_admit_later_input(monkeypatch):
    gate = Admission("i", "g")
    monkeypatch.setattr(maintenance, "active", gate)

    @runtime_admission
    async def input_message():
        pytest.fail("input reached")

    async def socket(scope, receive, send):
        assert gate.inflight == 1
        gate.fence("i", "g")
        with pytest.raises(MaintenanceRefused):
            await input_message()

    await AdmissionMiddleware(socket, gate)({"type": "websocket", "path": "/ws"}, None, None)
    assert gate.inflight == 0


@pytest.mark.asyncio
async def test_cleanup_counts_before_fence_and_refuses_after(monkeypatch):
    from atc.api.routers import system

    gate = Admission("i", "g")
    monkeypatch.setattr(maintenance, "active", gate)
    entered, resume = asyncio.Event(), asyncio.Event()

    async def cleanup(db):
        assert gate.inflight == 1
        entered.set()
        await resume.wait()
        return {"ace": 0, "manager": 0, "tower": 0}

    effect = AsyncMock(side_effect=cleanup)
    monkeypatch.setattr(system, "run_startup_cleanup", effect)
    app = FastAPI()
    app.state.db = object()
    app.include_router(system.router, prefix="/api/system")
    app.add_middleware(AdmissionMiddleware, gate=gate)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://fixture"
    ) as client:
        task = asyncio.create_task(client.get("/api/system/cleanup"))
        await entered.wait()
        gate.fence("i", "g")
        assert gate.inflight == 1
        resume.set()
        assert (await task).status_code == 200
        assert gate.inflight == 0
        assert (await client.get("/api/system/cleanup")).status_code == 503
        assert (await client.get("/api/system/cleanup/")).status_code == 503
    assert effect.await_count == 1


@pytest.mark.asyncio
async def test_http_runtime_overlap_finishes_without_partial_effects(monkeypatch):
    from atc.runtime.service import RuntimeService

    gate = Admission("i", "g")
    monkeypatch.setattr(maintenance, "active", gate)
    provider = SimpleNamespace(prepare_workspace=AsyncMock())
    runtime = RuntimeService()
    monkeypatch.setattr(runtime, "get_provider", lambda name: provider)
    entered, resume = asyncio.Event(), asyncio.Event()
    effects = []
    app = FastAPI()
    app.add_middleware(AdmissionMiddleware, gate=gate)

    @app.post("/start")
    async def start():
        effects.append("row-created")
        entered.set()
        await resume.wait()
        await runtime.prepare_workspace(SimpleNamespace(provider_name="fixture"))
        effects.append("prepared")
        return {}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://fixture"
    ) as client:
        task = asyncio.create_task(client.post("/start"))
        await entered.wait()
        gate.fence("i", "g")
        assert gate.inflight == 1
        resume.set()
        assert (await task).status_code == 200
        assert (await client.post("/start")).status_code == 503
    assert effects == ["row-created", "prepared"]
    assert gate.inflight == 0
    provider.prepare_workspace.assert_awaited_once()


@pytest.mark.asyncio
async def test_tower_delivery_counts_full_operation_and_refuses_before_db(monkeypatch):
    from atc.tower import session

    gate = Admission("i", "g")
    monkeypatch.setattr(maintenance, "active", gate)
    entered, resume = asyncio.Event(), asyncio.Event()
    record = SimpleNamespace(id="tower", tmux_pane="%fixture", status="working")

    async def lookup(*args):
        assert gate.inflight == 1
        entered.set()
        await resume.wait()
        return record

    db = AsyncMock(side_effect=lookup)
    send = AsyncMock()
    monkeypatch.setattr(session.db_ops, "get_session", db)
    monkeypatch.setattr(session, "_pane_is_alive", AsyncMock(return_value=True))
    monkeypatch.setattr(session, "_send_keys", send)
    task = asyncio.create_task(session.send_tower_message(object(), "tower", "fixture"))
    await entered.wait()
    gate.fence("i", "g")
    resume.set()
    await task
    assert gate.inflight == 0
    send.assert_awaited_once()
    with pytest.raises(MaintenanceRefused):
        await session.send_tower_message(object(), "tower", "refused")
    assert db.await_count == 1
    assert send.await_count == 1
