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
        ([("error", None)], "unknown"),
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


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", [None, "owner", "generation"])
async def test_owned_transport_fences_real_routes(monkeypatch, invalid):
    import json
    from tempfile import TemporaryDirectory

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from atc.core import maintenance
    from atc.core.maintenance_lifecycle import install

    # Keep the socket below Darwin's sockaddr_un path limit. The private
    # rendezvous belongs only to this synthetic native-owner fixture.
    with TemporaryDirectory(prefix="atc-ci-", dir="/tmp") as directory:
        path = directory + "/channel.sock"
        monkeypatch.setenv("ATC_MAINTENANCE_SOCKET", path)
        monkeypatch.setenv("ATC_MAINTENANCE_OWNER", "7")
        connections = asyncio.Queue()

        def connected(reader, writer):
            connections.put_nowait((reader, writer))

        server = await asyncio.start_unix_server(connected, path)
        async with server:
            app = install(FastAPI())
            effects = []

            @app.post("/mutate")
            async def mutate():
                effects.append("write")
                return {}

            async with app.router.lifespan_context(app):
                reader, writer = await asyncio.wait_for(connections.get(), 2)
                try:
                    gate = app.state.maintenance

                    async def exchange(operation, identity, owner=7):
                        writer.write(
                            json.dumps(
                                {
                                    "protocol_version": 1,
                                    "owner": owner,
                                    "operation": operation,
                                    "identity": identity,
                                }
                            ).encode()
                            + b"\n"
                        )
                        await writer.drain()
                        return await asyncio.wait_for(reader.readline(), 2)

                    identity = json.loads(await exchange("identity", None))
                    assert identity == {
                        "instance_id": gate.instance_id,
                        "generation": gate.generation,
                    }
                    binding = [gate.instance_id, gate.generation]
                    async with AsyncClient(
                        transport=ASGITransport(app=app), base_url="http://fixture"
                    ) as client:
                        # There is deliberately no HTTP maintenance authority.
                        assert (await client.post("/api/maintenance/fence")).status_code == 404
                        assert not gate.fenced
                        assert (await client.post("/mutate")).status_code == 200
                        if invalid is not None:
                            reply = await exchange(
                                "fence",
                                [gate.instance_id, "stale"] if invalid == "generation" else binding,
                                owner=8 if invalid == "owner" else 7,
                            )
                            assert reply == b""
                            assert not gate.fenced
                            assert (await client.post("/mutate")).status_code == 200
                            assert effects == ["write", "write"]
                        else:
                            response = json.loads(await exchange("fence", binding))
                            assert response["work"] == "unknown"
                            assert response["generation"] == gate.generation
                            assert response["admission_fenced"] is True
                            assert response["activation_allowed"] is False
                            assert (await client.post("/mutate")).status_code == 503
                            assert effects == ["write"]
                            assert json.loads(await exchange("fence", binding)) == response
                            assert json.loads(await exchange("status", binding)) == response
                finally:
                    writer.close()
                    await writer.wait_closed()
            assert maintenance.active is None
            assert gate.fenced
