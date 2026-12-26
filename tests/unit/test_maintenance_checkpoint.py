"""Disposable SQLite/process tests; never starts production resources."""

import asyncio
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import aiosqlite
import pytest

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
