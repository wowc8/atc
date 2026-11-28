"""Subscription bootstrap must precede live channel membership."""

import json
from unittest.mock import AsyncMock

from fastapi import WebSocketDisconnect

from atc.api.ws.hub import WsHub


async def test_terminal_channels_join_immediately_after_each_bootstrap() -> None:
    hub = WsHub()
    ws = AsyncMock()
    ws.receive_text.side_effect = [
        json.dumps({"channel": "subscribe", "data": ["terminal:a", "terminal:b"]}),
        WebSocketDisconnect(),
    ]
    seen = []

    async def bootstrap(socket, channel, resume):
        seen.append(channel)
        assert channel not in hub._clients[socket]
        if channel == "terminal:b":
            assert "terminal:a" in hub._clients[socket]
        await hub.broadcast(channel, "must not arrive before snapshot")
        await hub.send_to(socket, channel, {"type": "snapshot"})

    hub.on_subscribe(bootstrap)
    await hub.handle(ws)
    assert seen == ["terminal:a", "terminal:b"]
    assert ws.send_text.await_count == 2


async def test_broadcast_tolerates_connection_changes_during_send() -> None:
    hub = WsHub()
    first, second = AsyncMock(), AsyncMock()
    await hub.connect(first)
    hub.subscribe(first, ["terminal:a"])

    async def send(frame):
        await hub.connect(second)
        hub.subscribe(second, ["terminal:a"])

    first.send_text.side_effect = send
    await hub.broadcast("terminal:a", "first")
    first.send_text.assert_awaited_once()
    second.send_text.assert_not_awaited()
