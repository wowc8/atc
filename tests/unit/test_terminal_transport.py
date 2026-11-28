import asyncio
from unittest.mock import AsyncMock

from atc.api.ws.terminal import TerminalTransport
from atc.core.events import EventBus
from atc.terminal.pty_stream import PtyStreamPool, PtyStreamReader


async def test_replay_serializes_live_output_and_does_not_recapture() -> None:
    pool = PtyStreamPool(EventBus())
    reader = PtyStreamReader("leader", "%1", EventBus())
    pool._readers["leader"] = reader
    first = reader.history.append("request\n")
    second = reader.history.append("answer\n")
    hub = AsyncMock()
    transport = TerminalTransport(pool, hub)
    entered, release = asyncio.Event(), asyncio.Event()

    async def send(*args):
        entered.set()
        await release.wait()

    hub.send_to.side_effect = send
    replay = asyncio.create_task(
        transport.subscribe(
            None,
            "terminal:leader",
            {
                "epoch": reader.history.epoch,
                "end": first["end"],
            },
        )
    )
    await entered.wait()
    live = asyncio.create_task(transport.output({"session_id": "leader", "text": "tail\n"}))
    await asyncio.sleep(0)
    hub.broadcast.assert_not_called()
    release.set()
    await asyncio.gather(replay, live)
    assert hub.send_to.call_args.args[2] == second
    assert hub.broadcast.call_args.args[1]["start"] == second["end"]


async def test_evicted_replay_is_explicit_snapshot() -> None:
    pool = PtyStreamPool(EventBus())
    reader = PtyStreamReader("ace", "%1", EventBus())
    pool._readers["ace"] = reader
    pool.capture_pane = AsyncMock(return_value="retained response\n")
    hub = AsyncMock()
    await TerminalTransport(pool, hub).subscribe(None, "terminal:ace", {"epoch": "old", "end": 0})
    frame = hub.send_to.call_args.args[2]
    assert frame["type"] == "snapshot"
    assert frame["gap"] is True
    assert frame["text"] == "retained response\n"
