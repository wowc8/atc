"""Exercise normal lifespan wiring with every runtime service mocked."""

from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI

from atc.api.app import lifespan
from atc.config import Settings
from atc.state.db import run_migrations


@pytest.mark.parametrize("ordinary_quit", [False, True])
@pytest.mark.parametrize("paused,pending", [(True, False), (False, True), (False, False)])
async def test_paused_startup_does_not_consume_offsets_or_schedule_memory(
    tmp_path, monkeypatch, paused, pending, ordinary_quit
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ATC_HOME", str(tmp_path))
    database = tmp_path / "synthetic.db"
    await run_migrations(str(database))
    app = FastAPI()
    app.state.settings = Settings(database={"path": str(database)})
    app.state.settings.token_tracker.codex_enabled = True
    app.state.settings.tower.enabled = False
    app.state.settings.backup.auto_backup_enabled = False
    app.state.agents_paused = paused
    app.state.replacement_pending = pending
    if ordinary_quit:
        app.state.ordinary_quit_peer = object()
    for target in (
        "atc.api.app.EventBus",
        "atc.api.app.PtyStreamPool",
        "atc.core.heartbeat.HeartbeatMonitor",
        "atc.tracking.resources.ResourceMonitor",
        "atc.tracking.tokens.TokenTracker",
        "atc.tracking.github.GitHubTracker",
        "atc.backup.service.BackupService",
    ):
        service = Mock()
        service.start = AsyncMock()
        service.stop = AsyncMock()
        service.stop_auto_backup = AsyncMock()
        monkeypatch.setattr(target, Mock(return_value=service))
    codex, memory = Mock(), Mock()
    for service in (codex, memory):
        service.start = AsyncMock()
        service.stop = AsyncMock()
    monkeypatch.setattr("atc.providers.codex.usage.CodexUsageSyncService", Mock(return_value=codex))
    monkeypatch.setattr("atc.memory.cron.MemoryCron", Mock(return_value=memory))
    monkeypatch.setattr("atc.tower.controller.TowerController", Mock())
    monkeypatch.setattr("atc.core.cleanup.run_startup_cleanup", AsyncMock(return_value={}))
    bootstraps = AsyncMock()
    monkeypatch.setattr("atc.runtime.tmux.bootstrap.close_owned_bootstraps", bootstraps)
    monkeypatch.setattr("atc.agents.auth.get_auth_mode", Mock(return_value="none"))
    monkeypatch.setattr("atc.api.app._resolve_claude_binary", Mock())
    reconnect = AsyncMock(return_value={})
    smoke = AsyncMock()
    monkeypatch.setattr("atc.session.reconnect.reconnect_all", reconnect)
    monkeypatch.setattr("atc.core.health.run_startup_smoke_test", smoke)
    async with lifespan(app):
        pass
    if paused or pending:
        codex.start.assert_not_awaited()
        memory.start.assert_not_awaited()
        reconnect.assert_not_awaited()
        smoke.assert_not_awaited()
    else:
        codex.start.assert_awaited_once()
        memory.start.assert_awaited_once()
        reconnect.assert_awaited_once()
        smoke.assert_awaited_once()
    if ordinary_quit:
        bootstraps.assert_not_awaited()
    else:
        bootstraps.assert_awaited_once()
    codex.stop.assert_awaited_once()
    memory.stop.assert_awaited_once()
