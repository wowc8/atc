"""Restored private authority never clears ordinary startup blockers."""

from pathlib import Path

import pytest

from tests.unit.restored_source_binding import trusted_source
from tests.unit.test_restored_generation import prepared

pytest_plugins = ["tests.unit.test_portable_restore", "tests.unit.test_recovery_wizard"]


async def test_private_revalidation_and_ordinary_guard(source, disposable_home):
    from atc.backup.restored_generation import materialize_generation
    from atc.backup.restored_runtime import authorized, validate
    from atc.backup.review import guard_incomplete
    from atc.core.home_ownership import HomeLease

    home, prepared_record = await prepared(source)
    receipt = materialize_generation(home, prepared_record["transaction_id"])
    candidate = Path(receipt["home"])
    lease = HomeLease(candidate)
    try:
        assert validate(candidate, lease.fd, receipt["transaction_id"]) == receipt
        assert not authorized(candidate)
        with pytest.raises(ValueError):
            guard_incomplete(candidate)
        with pytest.raises(ValueError):
            validate(candidate, lease.fd, "wrong-transaction")
        with (candidate / "atc.db").open("ab") as out:
            out.write(b"changed")
        with pytest.raises(ValueError):
            validate(candidate, lease.fd, receipt["transaction_id"])
    finally:
        lease.close()


def test_environment_is_not_authority(tmp_path, monkeypatch):
    from atc.backup.restored_runtime import authorized

    monkeypatch.setenv("ATC_RESTORED_TRANSACTION", "pretend")
    assert not authorized(tmp_path)


async def test_isolated_inventory_and_private_channel(
    source, disposable_home, monkeypatch, tmp_path
):
    import asyncio
    import json
    import os

    import aiosqlite

    from atc.backup.restored_generation import materialize_generation
    from atc.backup.restored_runtime import authorized, create_app
    from atc.core.home_ownership import HomeLease
    from atc.core.maintenance import Admission, MaintenanceRefused
    from atc.core.owned_transport import serve

    home, record = await prepared(source)
    receipt = materialize_generation(home, record["transaction_id"])
    candidate = Path(receipt["home"])
    retained = HomeLease(candidate)
    app = None
    monkeypatch.setenv("ATC_HOME", str(candidate))
    monkeypatch.setenv("ATC_REPLACEMENT_LEASE", str(os.dup(retained.fd)))
    monkeypatch.setenv("ATC_REPLACEMENT_GENERATION", "2")
    monkeypatch.setenv("ATC_RESTORED_TRANSACTION", receipt["transaction_id"])
    with trusted_source(monkeypatch, tmp_path / "live-source", receipt):
        try:
            app = create_app()
            assert not authorized(candidate)
            gate = app.state.maintenance
            async with aiosqlite.connect(candidate / "atc.db") as db:
                assert (await gate.drain(db))["work"] == "idle"
                # The very same retained rows are NOT idle in an ordinary source gate.
                source_gate = Admission(gate.instance_id, gate.generation)
                source_gate.fence(source_gate.instance_id, source_gate.generation)
                assert (await source_gate.drain(db))["work"] == "unknown"
                gate.inflight = 1
                assert (await gate.drain(db))["work"] == "active"
                gate.inflight = 0
                await db.execute("UPDATE sessions SET tmux_pane='%999'")
                assert (await gate.drain(db))["work"] == "unknown"
                await db.execute("UPDATE sessions SET tmux_pane=NULL,status='working'")
                assert (await gate.drain(db))["work"] == "active"
                await db.rollback()
                gate.generation = "wrong"
                assert (await gate.drain(db))["work"] == "unknown"
                gate.generation = receipt["identity"]["generation"]
                with pytest.raises(MaintenanceRefused), gate.enter():
                    pass
                # Real owned transport, no HTTP server/provider/agent startup.
                app.state.db = db
                app.state.home_lease.ready = True
                import tempfile

                channel_home = tempfile.TemporaryDirectory(prefix="atc400-", dir="/tmp")
                rendezvous = Path(channel_home.name)
                socket = str(rendezvous / "owner.sock")
                result = asyncio.get_running_loop().create_future()

                async def native(reader, writer):
                    try:
                        writer.write(
                            json.dumps(
                                {
                                    "protocol_version": 1,
                                    "owner": 2,
                                    "operation": "replacement_ready",
                                    "identity": [gate.instance_id, gate.generation],
                                }
                            ).encode()
                            + b"\n"
                        )
                        await writer.drain()
                        result.set_result(json.loads(await reader.readline()))
                    except Exception as exc:
                        result.set_exception(exc)
                    finally:
                        writer.close()
                        await writer.wait_closed()

                server = await asyncio.start_unix_server(native, socket)
                async with server:
                    await asyncio.wait_for(serve(socket, 2, gate, app), 3)
                    response = await asyncio.wait_for(result, 1)
                channel_home.cleanup()
                assert response == {
                    "ready": True,
                    "mode": "normal",
                    "native_generation": 2,
                    "admission_fenced": True,
                    "agents_paused": True,
                }
                app.state.home_lease.close()
                assert (await gate.drain(db))["work"] == "unknown"
        finally:
            if app is not None:
                app.state.home_lease.close()
            retained.close()


async def test_populated_candidate_real_paused_server(
    source, disposable_home, monkeypatch, tmp_path
):
    """Real restored construction and HTTP startup; no native activation replay."""
    import asyncio
    import os
    import socket
    from unittest.mock import AsyncMock, Mock

    import httpx
    import uvicorn

    from atc.backup import restored_runtime
    from atc.backup.restored_generation import materialize_generation
    from atc.core.home_ownership import HomeLease

    home, record = await prepared(source)
    receipt = materialize_generation(home, record["transaction_id"])
    candidate = Path(receipt["home"])
    retained = HomeLease(candidate)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setenv("HOME", str(candidate))
    monkeypatch.setenv("ATC_HOME", str(candidate))
    monkeypatch.setenv("ATC_SERVER_PORT", str(port))
    monkeypatch.delenv("ATC_MAINTENANCE_SOCKET", raising=False)
    monkeypatch.setenv("ATC_REPLACEMENT_LEASE", str(os.dup(retained.fd)))
    monkeypatch.setenv("ATC_REPLACEMENT_GENERATION", "2")
    monkeypatch.setattr(
        "sys.argv", ["atc-server", "--maintenance-restored-candidate", receipt["transaction_id"]]
    )
    run = Mock()
    monkeypatch.setattr("atc.core.maintenance_shutdown.run", run)
    smoke = AsyncMock(side_effect=AssertionError("paused provider smoke"))
    reconnect = AsyncMock(side_effect=AssertionError("paused reconnect"))
    monkeypatch.setattr("atc.core.health.run_startup_smoke_test", smoke)
    monkeypatch.setattr("atc.session.reconnect.reconnect_all", reconnect)
    # Fail closed if any paused consumer attempts a subprocess (gh/provider/tmux).
    subprocess = AsyncMock(side_effect=AssertionError("paused subprocess"))
    monkeypatch.setattr("asyncio.create_subprocess_exec", subprocess)
    app = None
    task = None
    with trusted_source(monkeypatch, tmp_path / "live-source", receipt):
        try:
            restored_runtime.main()
            app = run.call_args.args[0]
            assert run.call_args.kwargs == {"host": "127.0.0.1", "port": port, "reload": False}
            assert app.state.settings.server.port == port
            assert app.state.replacement_pending is True
            server = uvicorn.Server(uvicorn.Config(app, **run.call_args.kwargs, log_level="error"))
            task = asyncio.create_task(server.serve())
            for _ in range(100):
                if server.started or task.done():
                    break
                await asyncio.sleep(0.01)
            assert server.started
            async with httpx.AsyncClient() as client:
                response = await client.get(f"http://127.0.0.1:{port}/api/health")
                assert response.status_code == 200
            assert (await app.state.maintenance.drain(app.state.db))["work"] == "idle"
            for name in (
                "heartbeat_monitor",
                "resource_monitor",
                "token_tracker",
                "codex_usage_sync",
                "github_tracker",
                "memory_cron",
            ):
                assert getattr(app.state, name)._task is None, name
            assert app.state.memory_cron._running_job is None
            assert app.state.backup_service._auto_task is None
            smoke.assert_not_awaited()
            reconnect.assert_not_awaited()
            subprocess.assert_not_awaited()
        finally:
            if task is not None:
                server.should_exit = True
                await asyncio.wait_for(task, 5)
            if app is not None:
                app.state.home_lease.close()
            retained.close()
