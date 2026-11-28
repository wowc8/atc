"""Bounded in-process terminal replay; tmux remains the snapshot source."""

from __future__ import annotations

from collections import deque
from typing import Any
from uuid import uuid4


class TerminalHistory:
    """Replay complete frames after a cursor, or explicitly require a snapshot.

    Limits are decoded characters, not lines or disk durability. A single frame
    larger than the limit is delivered live but cannot be replayed.
    """

    def __init__(self, limit: int = 8 * 1024 * 1024) -> None:
        self.epoch = uuid4().hex
        self.end = 0
        self.limit = limit
        self.retained_size = 0
        self._frames: deque[dict[str, Any]] = deque()

    def append(self, text: str) -> dict[str, Any]:
        start = self.end
        self.end += len(text)
        frame = {
            "type": "output",
            "epoch": self.epoch,
            "start": start,
            "end": self.end,
            "text": text,
        }
        self._frames.append(frame)
        self.retained_size += len(text)
        while self.retained_size > self.limit and self._frames:
            self.retained_size -= len(self._frames.popleft()["text"])
        return frame

    def replay(self, epoch: str, cursor: int) -> list[dict[str, Any]] | None:
        oldest = self._frames[0]["start"] if self._frames else self.end
        if epoch != self.epoch or not oldest <= cursor <= self.end:
            return None
        if cursor != self.end and not any(f["start"] == cursor for f in self._frames):
            return None
        return [frame for frame in self._frames if frame["start"] >= cursor]
