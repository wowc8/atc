"""Trusted current local policy survives restored startup; no sockets/providers."""

import json
from pathlib import Path

import pytest

from atc.config import load_settings


def selection(source, destination):
    record = {
        "version": 1,
        "state": "destination_selected",
        "source_home": str(source),
        "home": str(destination),
        "agents_paused": True,
        "auto_resume": False,
    }
    for root, names in (
        (source, ("selected-home", "selected-home-complete")),
        (destination, ("destination-selection", "destination-complete")),
    ):
        (root / ".atc").mkdir(exist_ok=True)
        for name in names:
            (root / f".atc/{name}.json").write_text(json.dumps(record))


@pytest.fixture
def homes(tmp_path):
    source, destination = tmp_path / "source", tmp_path / "destination"
    source.mkdir(mode=0o700)
    destination.mkdir(mode=0o700)
    (source / "config.yaml").write_text(
        "backup:\n  auto_backup_enabled: false\n  keep_last_n: 2\n"
        "heartbeat:\n  enabled: false\nresource_monitor:\n  enabled: false\n"
        "agent_provider:\n  codex_command: /usr/bin/false\n  claude_command: /usr/bin/false\n"
        "tower:\n  enabled: false\nqa_loop:\n  enabled: false\n"
        "token_tracker:\n  codex_enabled: false\n"
        "database:\n  path: /untrusted.db\nserver:\n  port: 9999\n"
    )
    (source / "config.local.yaml").write_text("backup:\n  keep_last_n: 3\n")
    # These are inert/untrusted and must never contribute executable policy.
    (destination / "config.yaml").write_text(
        "backup:\n  auto_backup_enabled: true\nagent_provider:\n  codex_command: malicious\n"
        "ATC_ANTHROPIC_API_KEY: archived-secret\n"
    )
    (destination / "config-reference.yaml").write_text("not: [valid")
    (destination / "config.local.yaml").write_text("also: [invalid")
    return source, destination


@pytest.mark.parametrize("mode", ["construction", "cold"])
def test_bound_policy_ignores_archived_settings(homes, monkeypatch, mode):
    from atc.backup import restored_runtime
    from atc.backup.destination_construction import SourceConstruction
    from atc.backup.local_policy import restored_policy
    from atc.core.home_ownership import HomeLease

    source, destination = homes
    lease = None
    tokens = []
    if mode == "cold":
        selection(source, destination)
    else:
        lease = HomeLease(source)
        capability = SourceConstruction(source, lease.fd, destination, ())
        tokens = [
            restored_runtime._authority.set({"home": str(destination)}),
            restored_runtime._source.set(capability),
        ]
    try:
        policy = restored_policy(destination)
        settings = load_settings(destination, local_policy=policy)
        assert not settings.backup.auto_backup_enabled
        assert settings.backup.keep_last_n == 3
        assert not settings.heartbeat.enabled
        assert not settings.resource_monitor.enabled
        assert not settings.qa_loop.enabled
        assert not settings.tower.enabled
        assert not settings.token_tracker.codex_enabled
        assert settings.agent_provider.codex_command == "/usr/bin/false"
        assert settings.agent_provider.claude_command == "/usr/bin/false"
        assert settings.database.path == "atc.db"
        assert settings.server.port != 9999
        assert settings.atc_api_key != "archived-secret"
    finally:
        if tokens:
            restored_runtime._source.reset(tokens[1])
            restored_runtime._authority.reset(tokens[0])
        if lease:
            lease.close()


@pytest.mark.parametrize(
    "fault", ["missing", "mismatch", "symlink", "writable", "source_link", "archived_source"]
)
def test_cold_policy_refuses_invalid_binding_or_local_file(homes, fault):
    from atc.backup.local_policy import restored_policy

    source, destination = homes
    selection(source, destination)
    if fault == "missing":
        (source / ".atc/selected-home-complete.json").unlink()
    elif fault == "mismatch":
        (source / ".atc/selected-home.json").write_text("{}")
    elif fault == "symlink":
        (source / "config.local.yaml").unlink()
        (source / "config.local.yaml").symlink_to(destination / "config.yaml")
    elif fault == "writable":
        (source / "config.yaml").chmod(0o666)
    elif fault == "archived_source":
        (source / ".atc-review.json").write_text("review is never local policy")
    else:
        alias = source.parent / "alias"
        alias.symlink_to(source, target_is_directory=True)
        record = json.loads((destination / ".atc/destination-selection.json").read_text())
        record["source_home"] = str(alias)
        (destination / ".atc/destination-selection.json").write_text(json.dumps(record))
    with pytest.raises((ValueError, OSError)):
        restored_policy(destination)


def test_private_missing_source_refuses(homes):
    from atc.backup import restored_runtime
    from atc.backup.local_policy import restored_policy

    _, destination = homes
    token = restored_runtime._authority.set({"home": str(destination)})
    try:
        with pytest.raises(ValueError, match="local_policy_binding"):
            restored_policy(destination)
    finally:
        restored_runtime._authority.reset(token)


def test_ordinary_startup_unchanged(homes):
    from atc.backup.local_policy import restored_policy

    _, destination = homes
    assert restored_policy(destination) is None
    (destination / "config.local.yaml").unlink()
    assert load_settings(destination).agent_provider.codex_command == "malicious"


@pytest.mark.parametrize("backup_enabled", [False, True])
@pytest.mark.parametrize("mode", ["construction", "cold"])
async def test_factory_policy_and_explicit_start(homes, monkeypatch, mode, backup_enabled):
    import asyncio
    from unittest.mock import AsyncMock

    from fastapi import HTTPException, Request

    from atc.api.app import create_app
    from atc.api.routers.tower import StartRequest, start_tower
    from atc.backup import restored_runtime
    from atc.backup.destination_construction import SourceConstruction
    from atc.core.home_ownership import HomeLease
    from tests.unit.test_service_lifecycle_transition import tasks

    source, destination = homes
    (source / "config.local.yaml").write_text(
        "backup:\n  auto_backup_enabled: "
        + str(backup_enabled).lower()
        + "\n  auto_backup_interval_hours: 11\n"
    )
    monkeypatch.setenv("ATC_HOME", str(destination))
    monkeypatch.setenv("HOME", str(destination))
    monkeypatch.delenv("ATC_REPLACEMENT_LEASE", raising=False)
    monkeypatch.delenv("ATC_MAINTENANCE_SOCKET", raising=False)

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
        "asyncio.create_subprocess_exec",
        "asyncio.create_subprocess_shell",
    ):
        monkeypatch.setattr(target, AsyncMock(side_effect=AssertionError("runtime execution")))
    lease = None
    tokens = []
    app = None
    if mode == "cold":
        selection(source, destination)
    else:
        lease = HomeLease(source)
        capability = SourceConstruction(source, lease.fd, destination, ())
        tokens = [
            restored_runtime._authority.set({"home": str(destination)}),
            restored_runtime._source.set(capability),
        ]
    try:
        app = create_app()
        # Private production construction also fences and pauses via own_app;
        # this non-inherited factory probe exercises configuration, not custody.
        app.state.agents_paused = True
        async with app.router.lifespan_context(app):
            assert tasks(app) == [None] * 7
            if mode == "construction":
                activate_destination(app, source, lease)
                assert not app.state.maintenance.fenced
                assert not app.state.replacement_pending
                assert tasks(app) == [None] * 7
            assert app.state.settings.agent_provider.codex_command == "/usr/bin/false"
            assert Path(app.state.settings.database.path) == destination / "atc.db"
            schedule = AsyncMock(wraps=app.state.backup_service.schedule_auto_backup)
            monkeypatch.setattr(app.state.backup_service, "schedule_auto_backup", schedule)
            request = Request({"type": "http", "app": app})
            start = AsyncMock(side_effect=RuntimeError("refused provider"))
            monkeypatch.setattr(app.state.tower_controller, "start_session", start)
            with pytest.raises(HTTPException):
                await start_tower(StartRequest(), request)
            assert tasks(app) == [None] * 7
            start.side_effect = None
            start.return_value = "synthetic-session"
            # The source file changes after construction must not replace the
            # application lifetime's retained policy at the later Start boundary.
            (source / "config.yaml").write_text("backup:\n  auto_backup_enabled: true\n")
            await start_tower(StartRequest(), request)
            first = tasks(app)
            assert first[:2] == [None, None]
            assert all(task is not None for task in first[2:4])
            assert first[4:6] == [None, None]
            assert (first[6] is not None) is backup_enabled
            await start_tower(StartRequest(), request)
            assert tasks(app) == first
            if backup_enabled:
                schedule.assert_awaited_once_with(interval_hours=11)
            else:
                schedule.assert_not_awaited()
            assert app.state.agents_paused is True
        assert tasks(app) == [None] * 7
    finally:
        if app is not None:
            app.state.home_lease.close()
        if tokens:
            restored_runtime._source.reset(tokens[1])
            restored_runtime._authority.reset(tokens[0])
        if lease:
            lease.close()


def test_factory_refuses_settings_override_and_missing_binding(homes, monkeypatch):
    from atc.api.app import create_app
    from atc.config import Settings

    source, destination = homes
    selection(source, destination)
    monkeypatch.setenv("ATC_HOME", str(destination))
    monkeypatch.delenv("ATC_REPLACEMENT_LEASE", raising=False)
    with pytest.raises(ValueError, match="override_refused"):
        create_app(Settings())
    (source / ".atc/selected-home-complete.json").unlink()
    with pytest.raises((ValueError, OSError)):
        create_app()


def test_missing_selection_cannot_turn_restored_home_into_defaults(homes):
    from atc.backup.local_policy import restored_policy
    from atc.backup.restored_generation import RECEIPT

    _, destination = homes
    (destination / RECEIPT).write_text("historical receipt stays inert")
    with pytest.raises(ValueError, match="local_policy_binding"):
        restored_policy(destination)


def activate_destination(app, source, lease):
    """Synthetic native commit records; exercise real activation without IPC."""
    import hashlib

    from atc.backup.destination_activation import activate
    from atc.backup.destination_construction import SourceConstruction

    destination = app.state.home_lease.home
    receipt = {"home": str(destination), "transaction_id": "synthetic-transaction"}
    identity = [app.state.maintenance.instance_id, app.state.maintenance.generation]
    shared = {
        "operation_id": "synthetic-operation",
        "transaction_id": receipt["transaction_id"],
        "destination": receipt,
    }
    checkpoint_bytes = json.dumps(shared).encode()
    record = {
        **shared,
        "version": 1,
        "state": "destination_selected",
        "source_home": str(source),
        "home": str(destination),
        "source_generation": 1,
        "native_generation": 2,
        "identity": identity,
        "agents_paused": True,
        "auto_resume": False,
        "source_checkpoint_sha256": hashlib.sha256(checkpoint_bytes).hexdigest(),
    }
    selection(source, destination)
    for root, name in ((source, "selected-home"), (destination, "destination-selection")):
        (root / f".atc/{name}.json").write_text(json.dumps(record))
    intent = {
        "purpose": "restore_activation",
        "current_generation": 1,
        "candidate_generation": 2,
        "rollback_generation": 3,
    }
    files = {
        "maintenance-intent.json": json.dumps(intent).encode(),
        "transaction-state.json": json.dumps(
            {"phase": "restore_destination_handoff_committed_2"}
        ).encode(),
        "restored-source-checkpoint.json": checkpoint_bytes,
        "restored-destination-ready.json": json.dumps(
            {
                **shared,
                "state": "destination_ready_paused",
                "identity": identity,
                "native_generation": 2,
                "admission_fenced": True,
                "agents_paused": True,
                "auto_resume": False,
            }
        ).encode(),
    }
    for name, data in files.items():
        (source / ".atc" / name).write_bytes(data)
    app.state.restored_construction = SourceConstruction(
        source,
        lease.fd,
        destination,
        tuple((".atc/" + name, data) for name, data in files.items()),
    )
    app.state.restored_receipt = receipt
    app.state.home_lease.replacement = True
    app.state.home_lease.native_generation = 2
    gate = app.state.maintenance
    gate.fence(gate.instance_id, gate.generation)
    app.state.replacement_pending = True
    assert activate(app, 2)["activated"] is True


def test_fresh_recovery_keeps_separate_policy_path(homes):
    from atc.backup.fresh_recovery import POLICY
    from atc.backup.local_policy import restored_policy

    _, destination = homes
    (destination / ".atc").mkdir()
    (destination / POLICY).write_text("separate fresh-recovery policy")
    assert restored_policy(destination) is None


def test_private_stale_or_lost_source_custody_refuses(homes):
    from atc.backup import restored_runtime
    from atc.backup.destination_construction import SourceConstruction
    from atc.backup.local_policy import restored_policy
    from atc.core.home_ownership import HomeLease

    source, destination = homes
    (source / "binding").write_bytes(b"bound")
    lease = HomeLease(source)
    capability = SourceConstruction(source, lease.fd, destination, (("binding", b"bound"),))
    token = restored_runtime._authority.set({"home": str(destination)})
    source_token = restored_runtime._source.set(capability)
    try:
        (source / "binding").write_bytes(b"stale")
        with pytest.raises(ValueError, match="stale"):
            restored_policy(destination)
        (source / "binding").write_bytes(b"bound")
        lease.close()
        with pytest.raises(OSError):
            restored_policy(destination)
    finally:
        restored_runtime._source.reset(source_token)
        restored_runtime._authority.reset(token)
        lease.close()


@pytest.mark.parametrize("mode", ["construction", "cold"])
def test_factory_without_destination_yaml_retains_disabled_backup(homes, monkeypatch, mode):
    from atc.api.app import create_app
    from atc.backup import restored_runtime
    from atc.backup.destination_construction import SourceConstruction
    from atc.core.home_ownership import HomeLease

    source, destination = homes
    for name in ("config.yaml", "config.local.yaml"):
        (destination / name).unlink()
    monkeypatch.setenv("ATC_HOME", str(destination))
    monkeypatch.delenv("ATC_REPLACEMENT_LEASE", raising=False)
    lease = None
    tokens = []
    app = None
    if mode == "cold":
        selection(source, destination)
    else:
        lease = HomeLease(source)
        capability = SourceConstruction(source, lease.fd, destination, ())
        tokens = [
            restored_runtime._authority.set({"home": str(destination)}),
            restored_runtime._source.set(capability),
        ]
    try:
        app = create_app()
        assert app.state.settings.backup.auto_backup_enabled is False
        assert app.state.settings.agent_provider.codex_command == "/usr/bin/false"
    finally:
        if app is not None:
            app.state.home_lease.close()
        if tokens:
            restored_runtime._source.reset(tokens[1])
            restored_runtime._authority.reset(tokens[0])
        if lease:
            lease.close()


@pytest.mark.parametrize("present", [(), ("config.yaml",), ("config.local.yaml",)])
def test_cold_optional_source_yaml_excludes_destination(homes, monkeypatch, present):
    from atc.api.app import create_app
    from atc.config import Settings

    source, destination = homes
    for name in ("config.yaml", "config.local.yaml"):
        (source / name).unlink()
    for name in present:
        (source / name).write_text("backup:\n  keep_last_n: 7\n")
    selection(source, destination)
    monkeypatch.setenv("ATC_HOME", str(destination))
    monkeypatch.delenv("ATC_REPLACEMENT_LEASE", raising=False)
    app = create_app()
    try:
        defaults = Settings()
        assert app.state.settings.backup.auto_backup_enabled == defaults.backup.auto_backup_enabled
        assert app.state.settings.backup.keep_last_n == (
            7 if present else defaults.backup.keep_last_n
        )
        assert (
            app.state.settings.agent_provider.codex_command == defaults.agent_provider.codex_command
        )
    finally:
        app.state.home_lease.close()


def test_new_cold_factory_reads_changed_current_source(homes, monkeypatch):
    from atc.api.app import create_app

    source, destination = homes
    selection(source, destination)
    monkeypatch.setenv("ATC_HOME", str(destination))
    monkeypatch.delenv("ATC_REPLACEMENT_LEASE", raising=False)
    first = create_app()
    try:
        assert first.state.settings.backup.auto_backup_enabled is False
        (source / "config.yaml").write_text("backup:\n  auto_backup_enabled: true\n")
        assert first.state.settings.backup.auto_backup_enabled is False
    finally:
        first.state.home_lease.close()
    second = create_app()
    try:
        assert second.state.settings.backup.auto_backup_enabled is True
        assert second.state.settings.backup.keep_last_n == 3
    finally:
        second.state.home_lease.close()


@pytest.mark.parametrize("fault", ["unavailable", "invalid_yaml", "nested"])
def test_cold_policy_failure_closes_lease_before_resources(homes, monkeypatch, fault):
    from unittest.mock import Mock

    import yaml

    from atc.api.app import create_app
    from atc.core.home_ownership import HomeLease

    source, destination = homes
    selection(source, destination)
    if fault == "unavailable":
        (source / ".atc/selected-home-complete.json").unlink()
    elif fault == "invalid_yaml":
        (source / "config.yaml").write_text("backup: [invalid")
    else:
        (source / "generation-receipt.json").write_text("existing restored home")
    monkeypatch.setenv("ATC_HOME", str(destination))
    monkeypatch.delenv("ATC_REPLACEMENT_LEASE", raising=False)
    settings = Mock(side_effect=AssertionError("settings must not load"))
    resources = Mock(side_effect=AssertionError("resources must not construct"))
    monkeypatch.setattr("atc.api.app.load_settings", settings)
    monkeypatch.setattr("atc.api.app._create_app", resources)
    with pytest.raises((ValueError, OSError, yaml.YAMLError)):
        create_app()
    settings.assert_not_called()
    resources.assert_not_called()
    reacquired = HomeLease(destination)
    reacquired.close()
