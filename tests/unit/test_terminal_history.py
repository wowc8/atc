"""Regression coverage for terminal history, not just the visible screen."""

from unittest.mock import AsyncMock, patch

from atc.core.events import EventBus
from atc.terminal.pty_stream import PtyStreamPool, PtyStreamReader


async def test_backfill_requests_all_retained_history_without_stripping() -> None:
    pool = PtyStreamPool(EventBus())
    pool._readers["tower"] = PtyStreamReader("tower", "%1", EventBus())
    response = "  request\n" + "response line\n" * 6000 + "  last line  \n"
    with patch.object(PtyStreamReader, "_run_tmux", new_callable=AsyncMock) as run:
        run.return_value = response
        assert await pool.capture_pane("tower") == response
        args = run.call_args.args
        assert args[args.index("-S") + 1] == "-"
        assert "-J" in args


async def test_tmux_capture_preserves_whitespace() -> None:
    process = AsyncMock()
    process.communicate.return_value = (b"  indented\n\n", b"")
    process.returncode = 0
    with patch("asyncio.create_subprocess_exec", return_value=process):
        assert await PtyStreamReader._run_tmux("capture-pane") == "  indented\n\n"


async def test_reader_decodes_utf8_across_fifo_chunks() -> None:
    bus = EventBus()
    reader = PtyStreamReader("ace", "%2", bus)
    received = []
    bus.subscribe("pty_output", lambda data: received.append(data))
    await reader._dispatch(b"answer \xe2")
    await reader._dispatch(b"\x9c\x93\n")
    assert "".join(event["text"] for event in received) == "answer ✓\n"
