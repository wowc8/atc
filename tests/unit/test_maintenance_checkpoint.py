"""Disposable SQLite/process tests; never starts production resources."""

import asyncio
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import aiosqlite
import pytest

import atc.core.maintenance_checkpoint as checkpoint_module
from atc.core.home_ownership import HomeLease
from atc.core.maintenance import Admission, MaintenanceRefused
from atc.core.maintenance_checkpoint import checkpoint


@pytest.mark.asyncio
async def test_checkpoint_empty_inventory(tmp_path):
    db_path = tmp_path / "state.db"
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE sessions(status, id, provider, host, tmux_pane)")
        db.execute("CREATE TABLE unknown_payload(value)")
        db.execute("INSERT INTO unknown_payload VALUES ('preserve')")
    lease = HomeLease(tmp_path)
    gate = Admission(lease.instance_id, lease.generation)
    app = SimpleNamespace(state=SimpleNamespace(home_lease=lease))
    async with aiosqlite.connect(db_path) as db:
        app.state.db = db
        gate.fence(gate.instance_id, gate.generation)
        result = await checkpoint(app, gate)
        assert result["activation_allowed"] is False
        assert lease.fd >= 0
        with sqlite3.connect(result["database_checkpoint"]) as copy:
            assert copy.execute("SELECT value FROM unknown_payload").fetchone() == ("preserve",)
        with pytest.raises(FileExistsError):
            await checkpoint(app, gate)
    lease.close()


@pytest.mark.asyncio
async def test_ordinary_relaunch_retains_prior_generation_checkpoint(tmp_path):
    path = tmp_path / "state.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE sessions(status, id, provider, host, tmux_pane)")
    snapshots = []
    for _ in range(2):
        lease = HomeLease(tmp_path)
        gate = Admission(lease.instance_id, lease.generation)
        gate.fence(gate.instance_id, gate.generation)
        try:
            async with aiosqlite.connect(path) as db:
                app = SimpleNamespace(state=SimpleNamespace(home_lease=lease, db=db))
                result = await checkpoint(app, gate)
                snapshot = Path(result["database_checkpoint"])
                snapshots.append((snapshot, snapshot.read_bytes()))
                with pytest.raises(FileExistsError):
                    await checkpoint(app, gate)
        finally:
            lease.close()
    assert snapshots[0][0] != snapshots[1][0]
    assert all(path.read_bytes() == data for path, data in snapshots)


@pytest.mark.asyncio
async def test_escaped_writer_refused(tmp_path):
    path = tmp_path / "state.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE sessions(status, id, provider, host, tmux_pane)")
    lease = HomeLease(tmp_path)
    gate = Admission(lease.instance_id, lease.generation)
    gate.fence(gate.instance_id, gate.generation)
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import os,sqlite3,sys; os.setsid(); c=sqlite3.connect(sys.argv[1]); "
            "c.execute('BEGIN IMMEDIATE'); print('ready',flush=True); sys.stdin.read()",
            str(path),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert await asyncio.to_thread(child.stdout.readline) == "ready\n"
        async with aiosqlite.connect(path) as db:
            app = SimpleNamespace(state=SimpleNamespace(home_lease=lease, db=db))
            with pytest.raises(sqlite3.OperationalError):
                await checkpoint(app, gate)
        assert not (tmp_path / ".atc" / "database-checkpoint.sqlite3").exists()
    finally:
        child.communicate("", timeout=3)
        lease.close()


@pytest.mark.asyncio
async def test_retained_unknown_refused(tmp_path):
    path = tmp_path / "state.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE sessions(status, id, provider, host, tmux_pane)")
        db.execute("INSERT INTO sessions VALUES ('idle','retained','builtin','local',NULL)")
    lease = HomeLease(tmp_path)
    gate = Admission(lease.instance_id, lease.generation)
    gate.fence(gate.instance_id, gate.generation)
    try:
        async with aiosqlite.connect(path) as db:
            app = SimpleNamespace(state=SimpleNamespace(home_lease=lease, db=db))
            with pytest.raises(MaintenanceRefused):
                await checkpoint(app, gate)
    finally:
        lease.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("cancellations", [1, 2, "timeout_teardown"])
@pytest.mark.parametrize("worker_fails", [False, True])
async def test_real_snapshot_cancellation_join(tmp_path, monkeypatch, cancellations, worker_fails):
    path = tmp_path / "state.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE sessions(status, id, provider, host, tmux_pane)")
        db.commit()
    lease = HomeLease(tmp_path)
    gate = Admission(lease.instance_id, lease.generation)
    gate.fence(gate.instance_id, gate.generation)
    reached, release, finished = (threading.Event() for _ in range(3))
    fsync, snapshot = os.fsync, checkpoint_module._snapshot

    def controlled_fsync(fd):
        if any((tmp_path / ".atc").glob("database-checkpoint-*.sqlite3")) and not reached.is_set():
            reached.set()
            if not release.wait(3):
                raise TimeoutError("test worker was not released")
            if worker_fails:
                raise OSError("injected snapshot fsync failure")
        return fsync(fd)

    def tracked_snapshot(*args):
        try:
            return snapshot(*args)
        finally:
            finished.set()

    monkeypatch.setattr(checkpoint_module.os, "fsync", controlled_fsync)
    monkeypatch.setattr(checkpoint_module, "_snapshot", tracked_snapshot)
    timeout = asyncio.timeout(None)

    async def channel():
        async with timeout:
            return await checkpoint(app, gate)

    task = None
    try:
        async with aiosqlite.connect(path) as db:
            app = SimpleNamespace(state=SimpleNamespace(home_lease=lease, db=db))
            task = asyncio.create_task(channel())
            try:
                assert await asyncio.to_thread(reached.wait, 2)
                if cancellations == "timeout_teardown":
                    timeout.reschedule(asyncio.get_running_loop().time())
                else:
                    task.cancel("original cancellation")
                await asyncio.sleep(0.02)
                assert not task.done()
                if cancellations != 1:
                    task.cancel("teardown cancellation")
                    await asyncio.sleep(0.02)
                assert not task.done(), "channel returned before real worker completion"
                assert not finished.is_set()
                assert lease.fd >= 0
                with (
                    closing(sqlite3.connect(path, timeout=0)) as contender,
                    pytest.raises(sqlite3.OperationalError),
                ):
                    contender.execute("BEGIN IMMEDIATE")
            finally:
                release.set()
                if task is not None:
                    with pytest.raises(asyncio.CancelledError) as cancelled:
                        await task
            assert finished.is_set()
            if cancellations != "timeout_teardown":
                assert cancelled.value.args == ("original cancellation",)
            if worker_fails:
                assert isinstance(cancelled.value.__cause__, OSError)
            with closing(sqlite3.connect(path, timeout=0)) as contender:
                contender.execute("BEGIN IMMEDIATE")
                contender.rollback()
    finally:
        release.set()
        lease.close()
