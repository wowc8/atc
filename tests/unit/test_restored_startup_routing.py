"""Regression for the populated native candidate's endpoint and paused services."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from atc.config import load_settings


@pytest.mark.parametrize("port", [None, "63983"])
def test_restored_entry_uses_authoritative_port(tmp_path, monkeypatch, port):
    from atc.backup import restored_runtime

    # Restored network configuration must not defeat the desktop's endpoint.
    (tmp_path / "config.yaml").write_text("server:\n  host: 0.0.0.0\n  port: 8420\n")
    if port is None:
        monkeypatch.delenv("ATC_SERVER_PORT", raising=False)
    else:
        monkeypatch.setenv("ATC_SERVER_PORT", port)
    app = SimpleNamespace(state=SimpleNamespace(settings=load_settings(tmp_path)))
    monkeypatch.setattr(restored_runtime, "create_app", lambda: app)
    monkeypatch.setattr("sys.argv", ["atc-server", "--maintenance-restored-candidate", "tx"])
    run = Mock()
    monkeypatch.setattr("atc.core.maintenance_shutdown.run", run)
    restored_runtime.main()
    run.assert_called_once_with(app, host="127.0.0.1", port=int(port or 8420), reload=False)


@pytest.mark.parametrize("mode", ["paused", "replacement", "ordinary"])
async def test_real_lifespan_background_consumers(tmp_path, monkeypatch, mode):
    from atc.api.app import create_app
    from atc.config import Settings

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ATC_HOME", str(home))
    monkeypatch.setenv("HOME", str(home))
    # These are provider/process boundaries, not substitutes for the consumers.
    smoke = AsyncMock()
    reconnect = AsyncMock(return_value={})
    monkeypatch.setattr("atc.core.health.run_startup_smoke_test", smoke)
    monkeypatch.setattr("atc.session.reconnect.reconnect_all", reconnect)
    from atc.core.health import HealthResult

    smoke.return_value = HealthResult(ok=True, message="test", duration_ms=0)
    # Ordinary startup must still schedule each real consumer. Block only its
    # loop body to keep this positive control offline and deterministic.
    if mode == "ordinary":

        async def wait(*args, **kwargs):
            await asyncio.Event().wait()

        for target in (
            "atc.core.heartbeat.HeartbeatMonitor._monitor_loop",
            "atc.tracking.resources.ResourceMonitor._sample_loop",
            "atc.tracking.tokens.TokenTracker._poll_loop",
            "atc.providers.codex.usage.CodexUsageSyncService._poll_loop",
            "atc.tracking.github.GitHubTracker._poll_loop",
            "atc.memory.cron.MemoryCron._cron_loop",
            "atc.memory.cron.MemoryCron._run_job",
        ):
            monkeypatch.setattr(target, wait)
    app = create_app(Settings(database={"path": "atc.db"}))
    app.state.agents_paused = mode == "paused"
    app.state.replacement_pending = mode == "replacement"
    tasks = {}
    try:
        async with app.router.lifespan_context(app):
            for name in (
                "heartbeat_monitor",
                "resource_monitor",
                "token_tracker",
                "codex_usage_sync",
                "github_tracker",
                "memory_cron",
            ):
                service = getattr(app.state, name)
                tasks[name] = service._task
            tasks["backup_service"] = app.state.backup_service._auto_task
            if mode != "ordinary":
                smoke.assert_not_awaited()
                reconnect.assert_not_awaited()
        for name, task in tasks.items():
            assert (task is None) is (mode != "ordinary"), name
        for name in (
            "resource_monitor",
            "token_tracker",
            "codex_usage_sync",
            "github_tracker",
            "memory_cron",
        ):
            assert getattr(app.state, name)._task is None
    finally:
        app.state.home_lease.close()
