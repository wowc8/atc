"""A connected idle dashboard must not block owned Quit's drain."""
import asyncio

import aiosqlite
import pytest

from atc.core.maintenance import Admission, AdmissionMiddleware


@pytest.mark.asyncio
async def test_idle_socket_drains_but_post_fence_frame_never_runs():
    gate = Admission("i", "g")
    waiting, frame = asyncio.Event(), asyncio.Event()
    sent = []

    async def receive():
        assert gate.inflight == 0
        waiting.set()
        await frame.wait()
        return {"type": "websocket.receive", "text": "mutation"}

    async def send(message):
        sent.append(message)

    async def app(scope, receive, send):
        assert gate.inflight == 1
        await receive()
        pytest.fail("post-fence input reached application")

    task = asyncio.create_task(AdmissionMiddleware(app, gate)(
        {"type": "websocket", "path": "/ws"}, receive, send
    ))
    await waiting.wait()
    gate.fence("i", "g")
    async with aiosqlite.connect(":memory:") as db:
        await db.execute("CREATE TABLE sessions(status,id,provider,host,tmux_pane)")
        status = await gate.drain(db)
    assert status["work"] == "idle"
    assert status["inflight"] == 0
    frame.set()
    await task
    assert sent == [{"type": "websocket.close", "code": 1013}]
    assert gate.inflight == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["disconnect", "exception", "cancel"])
async def test_socket_receive_exit_never_leaks_accounting(outcome):
    gate = Admission("i", "g")

    async def receive():
        assert gate.inflight == 0
        if outcome == "exception":
            raise ValueError("fixture receive failed")
        if outcome == "cancel":
            raise asyncio.CancelledError
        return {"type": "websocket.disconnect", "code": 1000}

    async def app(scope, receive, send):
        message = await receive()
        assert message["type"] == "websocket.disconnect"
        assert gate.inflight == 1

    middleware = AdmissionMiddleware(app, gate)
    if outcome == "disconnect":
        await middleware({"type": "websocket"}, receive, None)
    else:
        with pytest.raises(ValueError if outcome == "exception" else asyncio.CancelledError):
            await middleware({"type": "websocket"}, receive, None)
    assert gate.inflight == 0
    assert not gate._owners


@pytest.mark.asyncio
async def test_frame_processing_remains_counted_until_next_receive():
    gate = Admission("i", "g")
    async def receive():
        assert gate.inflight == 0
        return {"type": "websocket.receive", "text": "input"}
    async def app(scope, receive, send):
        await receive()
        assert gate.inflight == 1
        gate.fence("i", "g")
        assert (await gate.drain(None))["work"] == "active"
    await AdmissionMiddleware(app, gate)({"type": "websocket"}, receive, None)
    assert gate.inflight == 0
