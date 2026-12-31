"""Resource-only Quit with real disposable SQLite and synthetic lifecycle/tasks."""

import asyncio
import socket
from contextlib import asynccontextmanager
from types import SimpleNamespace

import aiosqlite
import pytest
from fastapi import FastAPI

from atc.core import maintenance, owned_transport
from atc.core.home_ownership import HomeLease, own_app
from atc.core.maintenance_lifecycle import install
from atc.core.ordinary_quit import prepare


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["empty", "history", "working", "helper", "orphan"])
async def test_choice_cancel_confirm_and_preserved_history(tmp_path, kind):
    async with aiosqlite.connect(":memory:") as db:
        await db.execute("CREATE TABLE sessions(status)")
        await db.execute("CREATE TABLE provider_helper_runs(status)")
        if kind in {"history", "working"}:
            await db.execute("INSERT INTO sessions VALUES (?)", (kind,))
        if kind in {"helper", "orphan"}:
            await db.execute("INSERT INTO provider_helper_runs VALUES ('running')")
        app = SimpleNamespace(
            state=SimpleNamespace(
                db=db,
                home_lease=SimpleNamespace(fd=1, home=tmp_path),
                maintenance_shutdown=lambda: pytest.fail("prepare must not start shutdown"),
            )
        )
        gate = maintenance.Admission("i", "g")
        left, right = socket.socketpair()
        try:
            result = await prepare(app, gate, left, leave_work_running=False)
            if kind != "empty":
                assert result == "choice_required"
                assert not gate.fenced
                assert not hasattr(app.state, "ordinary_quit_peer")
                # Cancellation is no operation; future normal work remains admitted.
                with gate.enter():
                    pass
                result = await prepare(app, gate, left, leave_work_running=True)
            assert result == "shutdown_requested"
            assert gate.fenced
            assert not hasattr(app.state, "maintenance_handoff")
            with pytest.raises(maintenance.MaintenanceRefused), gate.enter():
                pass
            for table, expected in (
                ("sessions", kind in {"history", "working"}),
                ("provider_helper_runs", kind in {"helper", "orphan"}),
            ):
                async with db.execute(f"SELECT COUNT(*) FROM {table}") as cursor:
                    assert (await cursor.fetchone())[0] == int(expected)
            assert not (tmp_path / ".atc").exists()
        finally:
            peer = getattr(app.state, "ordinary_quit_peer", None)
            if peer is not None:
                peer.close()
            left.close()
            right.close()


@pytest.mark.asyncio
async def test_inflight_and_unresolved_intent_refuse_without_effects(tmp_path):
    async with aiosqlite.connect(":memory:") as db:
        await db.execute("CREATE TABLE sessions(status)")
        await db.execute("CREATE TABLE provider_helper_runs(status)")
        app = SimpleNamespace(
            state=SimpleNamespace(
                db=db,
                home_lease=SimpleNamespace(fd=1, home=tmp_path),
                maintenance_shutdown=lambda: None,
            )
        )
        gate = maintenance.Admission("i", "g")
        with gate.enter():
            assert await prepare(app, gate, None, leave_work_running=True) == "busy"
        assert not gate.fenced
        (tmp_path / ".atc").mkdir()
        for marker in ("maintenance-intent.json", "maintenance-intent.cleanup-pending"):
            path = tmp_path / ".atc" / marker
            path.write_bytes(b"original unresolved intent")
            with pytest.raises(
                maintenance.MaintenanceRefused, match="maintenance_recovery_required"
            ):
                await prepare(app, gate, None, leave_work_running=True)
            assert path.read_bytes() == b"original unresolved intent"
            path.unlink()
        assert not gate.fenced
        await db.execute("DROP TABLE provider_helper_runs")
        with pytest.raises(maintenance.MaintenanceRefused, match="inventory_unavailable"):
            await prepare(app, gate, None, leave_work_running=True)
        assert not gate.fenced


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [None, "finalizer", "cancel"])
async def test_completion_only_after_database_and_finalizers(tmp_path, monkeypatch, failure):
    # No server/listener/provider: synthetic resources behind real lifecycle owners.
    monkeypatch.setattr(owned_transport, "start", lambda app, gate: None)
    events = []
    left, right = socket.socketpair()
    right.setblocking(False)
    lease = HomeLease(tmp_path)

    @asynccontextmanager
    async def resources(app):
        async with aiosqlite.connect(":memory:") as db:
            app.state.db = db
            await db.execute("CREATE TABLE sessions(status)")
            await db.execute("CREATE TABLE provider_helper_runs(status)")
            yield
        events.append("db-closed")
        if failure == "finalizer":
            raise RuntimeError("injected finalizer failure")
        if failure == "cancel":
            raise asyncio.CancelledError
        events.append("resources-closed")

    app = own_app(install(FastAPI(lifespan=resources)), lease, mode="normal")
    app.state.maintenance_shutdown = lambda: None
    try:

        async def run():
            async with app.router.lifespan_context(app):
                assert (
                    await prepare(app, app.state.maintenance, left, leave_work_running=False)
                    == "shutdown_requested"
                )
                with pytest.raises(BlockingIOError):
                    right.recv(1)

        if failure:
            with pytest.raises(RuntimeError if failure == "finalizer" else asyncio.CancelledError):
                await run()
            with pytest.raises(BlockingIOError):
                right.recv(1)
            assert lease.fd >= 0
            assert maintenance.active is app.state.maintenance
        else:
            await run()
            assert events == ["db-closed", "resources-closed"]
            assert right.recv(1) == b"Q"
            left.close()
            assert right.recv(1) == b""
            assert lease.fd == -1
            assert maintenance.active is None
        assert not (tmp_path / ".atc").exists()
    finally:
        peer = getattr(app.state, "ordinary_quit_peer", None)
        if peer is not None:
            peer.close()
        left.close()
        right.close()
        lease.close()
        maintenance.active = None


@pytest.mark.asyncio
async def test_background_provider_job_holds_admission_until_complete(monkeypatch, tmp_path):
    from atc.memory.consolidation import MemoryConsolidation
    from atc.memory.cron import MemoryCron

    started = asyncio.Event()
    finish = asyncio.Event()
    gate = maintenance.Admission("i", "g")
    calls = []

    @asynccontextmanager
    async def connection(self):
        yield object()

    async def consolidate(*args):
        calls.append("provider-request")
        started.set()
        await finish.wait()
        return SimpleNamespace(status="done", entries_written=0)

    monkeypatch.setattr(MemoryCron, "_connection", connection)
    monkeypatch.setattr(MemoryConsolidation, "run_consolidation", consolidate)
    cron = MemoryCron(str(tmp_path / "unused"), object())
    maintenance.active = gate
    task = asyncio.create_task(cron._run_job("synthetic"))
    try:
        await started.wait()
        assert gate.inflight == 1
        gate.fence("i", "g")
        finish.set()
        await task
        assert gate.inflight == 0
        with pytest.raises(maintenance.MaintenanceRefused):
            await cron._run_job("after-fence")
        assert calls == ["provider-request"]
    finally:
        finish.set()
        await asyncio.gather(task, return_exceptions=True)
        maintenance.active = None


@pytest.mark.asyncio
async def test_backup_snapshot_holds_admission_until_worker_returns(monkeypatch, tmp_path):
    from atc.backup.service import BackupService

    started = asyncio.Event()
    finish = asyncio.Event()
    calls = []

    async def worker(function):
        calls.append("worker")
        started.set()
        await finish.wait()
        return (1, {})

    monkeypatch.setattr(asyncio, "to_thread", worker)
    service = BackupService.__new__(BackupService)
    service._db_path = tmp_path / "unused.db"
    service._config_path = tmp_path / "unused.yaml"
    gate = maintenance.Admission("i", "g")
    maintenance.active = gate
    task = asyncio.create_task(service.create(tmp_path / "unused.atcb"))
    try:
        await started.wait()
        assert gate.inflight == 1
        gate.fence("i", "g")
        finish.set()
        await task
        assert gate.inflight == 0
        with pytest.raises(maintenance.MaintenanceRefused):
            await service.create(tmp_path / "never.atcb")
        assert calls == ["worker"]
    finally:
        finish.set()
        await asyncio.gather(task, return_exceptions=True)
        maintenance.active = None


@pytest.mark.asyncio
async def test_creation_finishing_during_inventory_snapshot_requires_retry(tmp_path):
    gate = maintenance.Admission("i", "g")

    class Snapshot:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def fetchone(self):
            # Snapshot was empty, but another admitted creation finishes before
            # the inventory await returns. Inflight alone would miss this race.
            with gate.enter():
                pass
            return (0, 0)

    app = SimpleNamespace(
        state=SimpleNamespace(
            db=SimpleNamespace(execute=lambda sql: Snapshot()),
            home_lease=SimpleNamespace(fd=1, home=tmp_path),
            maintenance_shutdown=lambda: None,
        )
    )
    assert await prepare(app, gate, None, leave_work_running=False) == "busy"
    assert not gate.fenced
    assert not hasattr(app.state, "ordinary_quit_peer")


@pytest.mark.asyncio
async def test_owned_channel_choice_then_confirm_preserves_retry_and_finalizer_order(
    tmp_path, monkeypatch
):
    import json

    from atc.core.owned_transport import serve

    private = tmp_path / ".atc"
    private.mkdir(mode=0o700)
    left, right = socket.socketpair()
    responses = []
    events = []
    reader = asyncio.StreamReader()
    monkeypatch.setattr(owned_transport, "start", lambda app, gate: None)
    lease = HomeLease(tmp_path)

    @asynccontextmanager
    async def resources(app):
        async with aiosqlite.connect(":memory:") as db:
            app.state.db = db
            await db.execute("CREATE TABLE sessions(status)")
            await db.execute("CREATE TABLE provider_helper_runs(status)")
            await db.execute("INSERT INTO sessions VALUES ('completed')")
            yield
        events.append("db-closed")

    app = own_app(install(FastAPI(lifespan=resources)), lease, mode="normal")
    gate = app.state.maintenance
    app.state.maintenance_shutdown = lambda: events.append("shutdown-requested")
    for operation in ("ordinary_quit", "ordinary_quit", "ordinary_quit_leave_work_running"):
        reader.feed_data(
            json.dumps(
                dict(
                    protocol_version=1,
                    owner=7,
                    operation=operation,
                    identity=[gate.instance_id, gate.generation],
                )
            ).encode()
            + b"\n"
        )
    reader.feed_eof()

    class Writer:
        def get_extra_info(self, name):
            return left

        def write(self, data):
            response = json.loads(data)
            responses.append(response)
            if response["ordinary_quit"] == "choice_required":
                assert not gate.fenced

        async def drain(self):
            pass

        def close(self):
            pass

        async def wait_closed(self):
            pass

    async def connect(*args, **kwargs):
        return reader, Writer()

    monkeypatch.setattr(asyncio, "open_unix_connection", connect)
    try:
        async with app.router.lifespan_context(app):
            await serve(str(private / "ipc"), 7, gate, app)
            assert [r["ordinary_quit"] for r in responses] == [
                "choice_required",
                "choice_required",
                "shutdown_requested",
            ]
            assert events == ["shutdown-requested"]
        assert events == ["shutdown-requested", "db-closed"]
        assert right.recv(1) == b"Q"
        assert not (private / "maintenance-intent.json").exists()
        assert not hasattr(app.state, "maintenance_handoff")
    finally:
        left.close()
        right.close()
        lease.close()
        maintenance.active = None


@pytest.mark.asyncio
async def test_bootstrap_shell_alone_requires_disclosure(tmp_path, monkeypatch):
    monkeypatch.setattr("atc.runtime.tmux.bootstrap.has_owned_bootstraps", lambda: True)
    async with aiosqlite.connect(":memory:") as db:
        await db.execute("CREATE TABLE sessions(status)")
        await db.execute("CREATE TABLE provider_helper_runs(status)")
        app = SimpleNamespace(
            state=SimpleNamespace(
                db=db,
                home_lease=SimpleNamespace(fd=1, home=tmp_path),
                maintenance_shutdown=lambda: None,
            )
        )
        gate = maintenance.Admission("i", "g")
        assert await prepare(app, gate, None, leave_work_running=False) == "choice_required"
        assert not gate.fenced


@pytest.mark.asyncio
@pytest.mark.parametrize("strict", [False, True])
async def test_ordinary_terminal_detach_failure_is_reported_after_reader_cleanup(
    monkeypatch, strict
):
    from unittest.mock import AsyncMock

    from atc.terminal.pty_stream import PtyStreamReader

    reader = PtyStreamReader("synthetic", "%1", object())
    reader._running = True
    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def read():
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            cleaned.set()

    reader._task = asyncio.create_task(read())
    await started.wait()
    monkeypatch.setattr(reader, "_run_tmux", AsyncMock(side_effect=OSError("detach failed")))
    if strict:
        with pytest.raises(OSError, match="detach failed"):
            await reader.stop(strict=True)
    else:
        await reader.stop()
    assert cleaned.is_set()
    assert reader._task is None
