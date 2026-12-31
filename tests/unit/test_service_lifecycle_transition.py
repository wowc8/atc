"""Non-socket regressions at the real lifespan and consent/admission call sites."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from fastapi import Request

from atc.api.app import create_app
from atc.api.routers.tower import StartRequest, start_tower
from atc.config import Settings
from atc.core.maintenance import MaintenanceRefused


@pytest.fixture
async def runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("ATC_HOME", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))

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
        "atc.backup.service.BackupService._auto_backup_loop",
    ):
        monkeypatch.setattr(target, wait)
    for target in (
        "atc.core.cleanup.run_startup_cleanup",
        "atc.session.reconnect.reconnect_all",
        "atc.core.health.run_startup_smoke_test",
    ):
        monkeypatch.setattr(target, AsyncMock(side_effect=AssertionError("historical replay")))
    app = create_app(Settings(database={"path": "atc.db"}, tower={"auto_start": False}))
    app.state.agents_paused = True
    try:
        async with app.router.lifespan_context(app):
            yield app
        assert tasks(app) == [None] * 7
    finally:
        app.state.home_lease.close()


def tasks(app):
    return [
        getattr(app.state, name)._task
        for name in (
            "heartbeat_monitor",
            "resource_monitor",
            "token_tracker",
            "github_tracker",
            "codex_usage_sync",
            "memory_cron",
        )
    ] + [app.state.backup_service._auto_task]


async def test_successful_start_owns_tasks_once_and_preserves_pause(runtime, monkeypatch):
    app = runtime
    assert tasks(app) == [None] * 7
    monkeypatch.setattr(app.state.tower_controller, "start_session", AsyncMock(return_value="new"))
    request = Request({"type": "http", "app": app})
    await asyncio.gather(*(start_tower(StartRequest(), request) for _ in range(4)))
    first = tasks(app)
    assert all(first[i] is not None for i in (0, 1, 2, 3, 6))
    assert first[4:6] == [None, None]
    await start_tower(StartRequest(), request)
    assert tasks(app) == first
    assert app.state.agents_paused is True
    await app.state.background_services.stop()
    assert tasks(app) == [None] * 7
    await app.state.background_services.authorized_work()
    assert tasks(app) == [None] * 7  # shutdown is terminal


async def test_failed_provider_start_keeps_services_off(runtime, monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setattr(
        runtime.state.tower_controller,
        "start_session",
        AsyncMock(side_effect=RuntimeError("provider failed")),
    )
    with pytest.raises(HTTPException):
        await start_tower(StartRequest(), Request({"type": "http", "app": runtime}))
    assert tasks(runtime) == [None] * 7


@pytest.mark.parametrize("paused", [False, True])
@pytest.mark.parametrize("purpose", ["signed_update", "restore_activation"])
async def test_verified_admission_policy(runtime, paused, purpose):
    from atc.core.owned_transport import activate_replacement

    app = runtime
    app.state.agents_paused = paused
    app.state.replacement_pending = True
    home = app.state.home_lease.home
    (home / ".atc").mkdir(exist_ok=True)
    intent = {
        "purpose": purpose,
        "current_generation": 1,
        "candidate_generation": 2,
        "rollback_generation": 3,
    }
    phase = "normal_handoff_committed_3"
    if purpose == "restore_activation":
        phase = "restore_source_handoff_committed_3"
        checkpoint = {
            "state": "source_checkpointed",
            "source_generation": 1,
            "operation_id": "op",
            "transaction_id": "tx",
            "destination": "dest",
        }
        receipt = {
            **checkpoint,
            "state": "source_rollback_committed",
            "identity": [app.state.maintenance.instance_id, app.state.maintenance.generation],
            "native_generation": 3,
            "agents_paused": True,
            "auto_resume": False,
        }
        for name, value in (
            ("restored-source-checkpoint", checkpoint),
            ("restored-source-rollback-commit", receipt),
        ):
            (home / f".atc/{name}.json").write_text(json.dumps(value))
    (home / ".atc/maintenance-intent.json").write_text(json.dumps(intent))
    (home / ".atc/transaction-state.json").write_text(json.dumps({"phase": "invalid"}))
    gate = app.state.maintenance
    gate.fenced = True
    with pytest.raises(MaintenanceRefused):
        await activate_replacement(app, gate, 3)
    assert tasks(app) == [None] * 7
    assert gate.fenced and app.state.replacement_pending
    (home / ".atc/transaction-state.json").write_text(json.dumps({"phase": phase}))
    original = app.state.token_tracker.start

    async def fail_after_start():
        await original()
        raise RuntimeError("admission start failed")

    app.state.token_tracker.start = fail_after_start
    with pytest.raises(RuntimeError, match="admission start failed"):
        await activate_replacement(app, gate, 3)
    assert tasks(app) == [None] * 7
    assert gate.fenced and app.state.replacement_pending
    app.state.token_tracker.start = original
    await asyncio.gather(*(activate_replacement(app, gate, 3) for _ in range(3)))
    first = tasks(app)
    await activate_replacement(app, gate, 3)
    assert tasks(app) == first
    assert not gate.fenced and not app.state.replacement_pending
    assert all(task is not None for task in tasks(app)[:4])
    assert all((task is None) == (paused or purpose != "signed_update") for task in tasks(app)[4:6])
    assert tasks(app)[6] is not None
    assert app.state.agents_paused == paused


async def test_disabled_services_and_partial_start_cleanup(runtime, monkeypatch):
    app = runtime
    app.state.settings.heartbeat.enabled = False
    app.state.settings.backup.auto_backup_enabled = False
    app.state.settings.token_tracker.codex_enabled = False
    original = app.state.token_tracker.start

    async def fail_after_start():
        await original()
        raise RuntimeError("partial startup")

    monkeypatch.setattr(app.state.token_tracker, "start", fail_after_start)
    with pytest.raises(RuntimeError, match="partial startup"):
        await app.state.background_services.authorized_work()
    assert tasks(app) == [None] * 7
    monkeypatch.setattr(app.state.token_tracker, "start", original)
    await app.state.background_services.authorized_work()
    assert tasks(app)[0] is None
    assert all(task is not None for task in tasks(app)[1:4])
    assert tasks(app)[4:] == [None, None, None]


async def test_lifespan_partial_start_closes_tasks_and_database(tmp_path, monkeypatch):
    from fastapi import FastAPI

    from atc.api.app import lifespan
    from atc.core.health import HealthResult
    from atc.tracking.tokens import TokenTracker

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ATC_HOME", str(tmp_path))

    async def wait(*args, **kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr("atc.core.heartbeat.HeartbeatMonitor._monitor_loop", wait)
    monkeypatch.setattr("atc.tracking.resources.ResourceMonitor._sample_loop", wait)
    monkeypatch.setattr("atc.tracking.tokens.TokenTracker._poll_loop", wait)
    monkeypatch.setattr("atc.core.cleanup.run_startup_cleanup", AsyncMock(return_value={}))
    monkeypatch.setattr("atc.session.reconnect.reconnect_all", AsyncMock(return_value={}))
    monkeypatch.setattr(
        "atc.core.health.run_startup_smoke_test",
        AsyncMock(return_value=HealthResult(ok=True, message="test", duration_ms=0)),
    )
    original = TokenTracker.start

    async def fail_after_start(self):
        await original(self)
        raise RuntimeError("lifespan partial start")

    monkeypatch.setattr(TokenTracker, "start", fail_after_start)
    app = FastAPI()
    app.state.settings = Settings(
        database={"path": str(tmp_path / "test.db")}, tower={"enabled": False}
    )
    with pytest.raises(RuntimeError, match="lifespan partial start"):
        async with lifespan(app):
            pytest.fail("failed startup must not yield")
    assert tasks(app) == [None] * 7
    with pytest.raises(ValueError, match="no active connection"):
        await app.state.db.execute("SELECT 1")


async def test_resource_monitor_config_disabled(runtime):
    runtime.state.settings.resource_monitor.enabled = False
    await runtime.state.background_services.authorized_work()
    assert runtime.state.resource_monitor._task is None


async def test_ordinary_policy_respects_disabled_codex(runtime):
    runtime.state.settings.token_tracker.codex_enabled = False
    runtime.state.agents_paused = False
    await runtime.state.background_services.authorized_work(ordinary=True)
    assert runtime.state.codex_usage_sync._task is None
    assert runtime.state.memory_cron._task is not None
