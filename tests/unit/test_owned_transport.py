"""Production owned-lifespan wiring, without normal runtime resources."""
import asyncio
from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI

from atc.core import owned_transport
from atc.core.home_ownership import HomeLease, own_app


@pytest.mark.asyncio
async def test_owned_startup_installs_exact_gate_and_awaits_channel_teardown(tmp_path, monkeypatch):
    events = []

    @asynccontextmanager
    async def lifespan(app):
        events.append("resources-start")
        yield
        events.append("resources-stop")

    async def channel():
        try:
            await asyncio.Event().wait()
        finally:
            events.append("channel-stop")

    def start(app, gate):
        assert gate is app.state.maintenance
        assert events == ["resources-start"]
        events.append("channel-start")
        return asyncio.create_task(channel())

    monkeypatch.setattr(owned_transport, "start", start)
    app = FastAPI(lifespan=lifespan)
    lease = HomeLease(tmp_path)
    own_app(app, lease, mode="normal")
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0)
        assert lease.ready
    assert events == ["resources-start", "channel-start", "channel-stop", "resources-stop"]
    assert lease.fd == -1
