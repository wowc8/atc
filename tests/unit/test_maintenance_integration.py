"""Synthetic production lifecycle boundary; never starts providers or real homes."""
import asyncio
from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI

from atc.core import maintenance, owned_transport
from atc.core.maintenance_lifecycle import install


@pytest.mark.asyncio
async def test_shared_gate_before_resources_and_awaited_channel_cleanup(monkeypatch):
    events = []

    @asynccontextmanager
    async def resources(app):
        assert maintenance.active is app.state.maintenance
        events.append("resources-start")
        yield
        events.append("resources-stop")

    async def channel():
        try:
            await asyncio.Event().wait()
        finally:
            events.append("channel-stop")

    def start(app, gate):
        assert gate is maintenance.active
        events.append("channel-start")
        return asyncio.create_task(channel())

    monkeypatch.setattr(owned_transport, "start", start)
    app = install(FastAPI(lifespan=resources))
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0)
        gate = app.state.maintenance
        gate.fence(gate.instance_id, gate.generation)
        with pytest.raises(maintenance.MaintenanceRefused), gate.enter():
            pass
    assert events == ["resources-start", "channel-start", "channel-stop", "resources-stop"]
    assert maintenance.active is None


@pytest.mark.asyncio
async def test_fresh_generation_and_no_duplicate_wrapper():
    first = install(FastAPI())
    second = install(FastAPI())
    assert first.state.maintenance.generation != second.state.maintenance.generation
    with pytest.raises(RuntimeError, match="already_installed"):
        install(first)
    async with first.router.lifespan_context(first):
        with pytest.raises(RuntimeError, match="already owns"):
            async with second.router.lifespan_context(second):
                pass
    assert maintenance.active is None
