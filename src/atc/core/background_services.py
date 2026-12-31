"""Process-owned service transition; never replays startup agent recovery."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

Operation = Callable[[], Awaitable[None]]


class BackgroundServices:
    """Serialize starts and shutdown, rolling back even a partially failed start."""

    def __init__(self, state: Any) -> None:
        self._state = state
        self._lock = asyncio.Lock()
        self._started: set[str] = set()
        self._closed = False

    async def authorized_work(self, *, ordinary: bool = False) -> None:
        async with self._lock:
            if self._closed:
                return
            state = self._state
            settings = state.settings
            services: list[tuple[str, bool, Operation, Operation]] = [
                (
                    "heartbeat",
                    settings.heartbeat.enabled,
                    state.heartbeat_monitor.start,
                    state.heartbeat_monitor.stop,
                ),
                (
                    "resources",
                    settings.resource_monitor.enabled,
                    state.resource_monitor.start,
                    state.resource_monitor.stop,
                ),
                ("tokens", True, state.token_tracker.start, state.token_tracker.stop),
                ("github", True, state.github_tracker.start, state.github_tracker.stop),
                (
                    "codex",
                    ordinary and settings.token_tracker.codex_enabled,
                    state.codex_usage_sync.start,
                    state.codex_usage_sync.stop,
                ),
                ("memory", ordinary, state.memory_cron.start, state.memory_cron.stop),
                (
                    "backup",
                    settings.backup.auto_backup_enabled,
                    self._start_backup,
                    state.backup_service.stop_auto_backup,
                ),
            ]
            attempted: list[tuple[str, Operation]] = []
            try:
                for name, enabled, start, stop in services:
                    if enabled and name not in self._started:
                        attempted.append((name, stop))
                        await start()
                        self._started.add(name)
            except BaseException:
                # Includes cancellation and a service that allocated before raising.
                for name, stop in reversed(attempted):
                    try:
                        await stop()
                    finally:
                        self._started.discard(name)
                raise

    async def _start_backup(self) -> None:
        await self._state.backup_service.schedule_auto_backup(
            interval_hours=self._state.settings.backup.auto_backup_interval_hours
        )

    async def stop(self) -> None:
        async with self._lock:
            if self._closed:
                return
            self._closed = True
            # Constructed but unstarted services also retain their existing stop contract.
            state = self._state
            await state.backup_service.stop_auto_backup()
            await state.memory_cron.stop()
            await state.github_tracker.stop()
            await state.codex_usage_sync.stop()
            await state.token_tracker.stop()
            await state.resource_monitor.stop()
            await state.heartbeat_monitor.stop()
            self._started.clear()
