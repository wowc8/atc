"""Serialize terminal snapshots/replay with live delivery for each session."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from atc.api.ws.hub import WsHub
    from atc.terminal.pty_stream import PtyStreamPool


class TerminalTransport:
    def __init__(self, pool: PtyStreamPool, hub: WsHub) -> None:
        self.pool = pool
        self.hub = hub
        self._locks: dict[str, asyncio.Lock] = {}

    def _lock(self, session_id: str) -> asyncio.Lock:
        return self._locks.setdefault(session_id, asyncio.Lock())

    async def output(self, data: dict[str, Any]) -> None:
        session_id = data.get("session_id", "")
        async with self._lock(session_id):
            reader = self.pool.get_reader(session_id)
            text = data.get("text", "")
            if reader and text:
                await self.hub.broadcast(f"terminal:{session_id}", reader.history.append(text))

    async def subscribe(self, ws: Any, channel: str, resume: Any = None) -> None:
        session_id = channel.removeprefix("terminal:")
        async with self._lock(session_id):
            reader = self.pool.get_reader(session_id)
            if reader is None:
                return
            if isinstance(resume, dict):
                epoch, cursor = resume.get("epoch"), resume.get("end")
                if isinstance(epoch, str) and isinstance(cursor, int):
                    frames = reader.history.replay(epoch, cursor)
                    if frames is not None:
                        for frame in frames:
                            await self.hub.send_to(ws, channel, frame)
                        return
            try:
                content = await self.pool.capture_pane(session_id)
            except (ValueError, RuntimeError):
                return
            await self.hub.send_to(
                ws,
                channel,
                {
                    "type": "snapshot",
                    "text": content,
                    "epoch": reader.history.epoch,
                    "end": reader.history.end,
                    "retention": "tmux-retained-history",
                    "gap": resume is not None,
                },
            )
