"""Offline normal-generation materialization; never launch a recovered runtime."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

import pytest

from tests.unit.test_restore_activation_consent import staged

pytest_plugins = ["tests.unit.test_portable_restore", "tests.unit.test_recovery_wizard"]


async def prepared(source):
    from atc.backup.activation import activation_plan, prepare_activation

    home = Path((await staged(source))["home"])
    return home, prepare_activation(home, activation_plan(home))


async def test_selected_sidecar_dispatch_materializes_without_runtime(source, disposable_home):
    import socket
    import subprocess
    import sys

    home, record = await prepared(source)
    before = {p.name: p.read_bytes() for p in home.iterdir()}
    parent, channel = socket.socketpair()
    parent.settimeout(10)
    try:
        worker = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "atc.server_main",
                "--maintenance-generation-worker",
                str(home),
                record["transaction_id"],
                str(channel.fileno()),
            ],
            pass_fds=(channel.fileno(),),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        channel.close()
        try:
            data = bytearray()
            while chunk := parent.recv(4096):
                data.extend(chunk)
                assert len(data) <= 65536
            _, errors = worker.communicate(timeout=10)
            assert worker.returncode == 0, errors.decode()
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.wait(timeout=5)
        receipt = json.loads(data)
        candidate = Path(receipt["home"])
        assert receipt == json.loads((candidate / "generation-receipt.json").read_bytes())
        assert receipt["state"] == "generation_materialized"
        assert receipt["runtime_enabled"] is False
        assert receipt["auto_resume"] is False
        assert {p.name: p.read_bytes() for p in home.iterdir()} == before
        with closing(sqlite3.connect(candidate / "atc.db")) as conn:
            assert conn.execute("SELECT status FROM sessions").fetchone() == ("disconnected",)
        from atc.core.home_ownership import HomeLease

        for selected in (home, candidate):
            lease = HomeLease(selected)
            lease.close()
    finally:
        parent.close()
        channel.close()


async def test_materializes_separate_paused_copy(source, disposable_home, monkeypatch):
    from atc.backup.restored_generation import materialize_generation
    from atc.backup.review import INCOMPLETE, guard_incomplete

    home, record = await prepared(source)
    before = {p.name: p.read_bytes() for p in home.iterdir()}
    forbidden = Mock(side_effect=AssertionError("normal runtime entered"))
    for target in ("atc.api.app.load_settings", "atc.api.app.run_migrations", "subprocess.Popen"):
        monkeypatch.setattr(target, forbidden)
    result = materialize_generation(home, record["transaction_id"])
    candidate = Path(result["home"])
    assert candidate != home and candidate.parent == home.parent
    assert result["state"] == "generation_materialized"
    assert result["runtime_enabled"] is False
    assert result["auto_resume"] is False
    assert result["identity"]["generation"] != record["document"]["identity"]["generation"]
    assert result["identity"]["instance_id"] == record["document"]["identity"]["instance_id"]
    assert (
        json.loads((candidate / INCOMPLETE).read_bytes())["transaction_id"]
        == record["transaction_id"]
    )
    assert {p.name: p.read_bytes() for p in home.iterdir()} == before
    assert not (candidate / "config.yaml").exists()
    with closing(sqlite3.connect(candidate / "atc.db")) as conn:
        assert conn.execute(
            "SELECT status,host,tmux_session,tmux_pane,auto_accept FROM sessions"
        ).fetchone() == ("disconnected", None, None, None, 0)
        assert conn.execute("SELECT count(*) FROM config").fetchone() == (0,)
        assert conn.execute("SELECT value FROM tower_memory").fetchone() == ("historical text",)
        assert conn.execute("PRAGMA quick_check").fetchall() == [("ok",)]
    for selected in (home, candidate):
        with pytest.raises(ValueError):
            guard_incomplete(selected)
    with pytest.raises((ValueError, FileExistsError)):
        materialize_generation(home, record["transaction_id"])
    for selected in (home, candidate):
        monkeypatch.setenv("ATC_HOME", str(selected))
        from atc.api.app import create_app

        with pytest.raises(ValueError):
            create_app()
    forbidden.assert_not_called()


@pytest.mark.parametrize("fault", ["wrong_transaction", "changed_db", "busy", "partial_pending"])
async def test_invalid_preparation_never_creates_candidate(source, disposable_home, fault):
    from atc.backup.activation import PENDING
    from atc.backup.restored_generation import materialize_generation
    from atc.core.home_ownership import HomeLease

    home, record = await prepared(source)
    tx = record["transaction_id"]
    lease = None
    if fault == "wrong_transaction":
        tx = "00000000-0000-4000-8000-000000000000"
    elif fault == "changed_db":
        (home / "atc.db").write_bytes((home / "atc.db").read_bytes() + b"changed")
    elif fault == "partial_pending":
        (home / PENDING).write_bytes(b"{")
    else:
        lease = HomeLease(home)
    entries = set(home.parent.iterdir())
    try:
        with pytest.raises((ValueError, OSError)):
            materialize_generation(home, tx)
    finally:
        if lease:
            lease.close()
    assert set(home.parent.iterdir()) == entries


@pytest.mark.parametrize(
    "boundary", ["reservation", "home", "blocker", "database", "paused", "receipt"]
)
async def test_failed_materialization_stays_blocked(source, disposable_home, monkeypatch, boundary):
    from atc.backup import restored_generation as module
    from atc.backup.review import guard_incomplete

    home, record = await prepared(source)
    before = {p.name: p.read_bytes() for p in home.iterdir()}

    def fail(name):
        if name == boundary:
            raise OSError("injected materialization failure")

    monkeypatch.setattr(module, "_boundary", fail)
    with pytest.raises(OSError, match="injected"):
        module.materialize_generation(home, record["transaction_id"])
    candidate = home.parent / (home.name + "-normal-" + record["transaction_id"])
    with pytest.raises(ValueError):
        guard_incomplete(candidate)
    with pytest.raises((ValueError, FileExistsError)):
        module.materialize_generation(home, record["transaction_id"])
    assert {p.name: p.read_bytes() for p in home.iterdir()} == before


async def test_work_is_interrupted_without_losing_history(source, disposable_home):
    from atc.backup.restored_generation import materialize_generation
    from atc.backup.service import BackupService

    original, database, _, parent = source
    with closing(sqlite3.connect(database)) as conn, conn:
        conn.execute(
            "INSERT INTO leaders(id,project_id,session_id,status,created_at,updated_at) "
            "VALUES('l','p','s','working','now','now')"
        )
        for status in ("pending", "in_progress", "done", "cancelled"):
            conn.execute(
                "INSERT INTO tasks(id,project_id,leader_id,title,status,assigned_to,"
                "created_at,updated_at) "
                "VALUES(?,'p','l','Task',?,'s','now','now')",
                (status, status),
            )
        for status in ("todo", "assigned", "in_progress", "review", "done", "error"):
            conn.execute(
                "INSERT INTO task_graphs(id,project_id,title,status,assigned_ace_id,"
                "created_at,updated_at) "
                "VALUES(?,'p','Graph',?,'s','now','now')",
                (status, status),
            )
        conn.execute(
            "INSERT INTO task_assignments(id,task_graph_id,ace_session_id,assignment_id,status,"
            "dispatch_verified,ace_reported_active,assignment_accepted,created_at,updated_at) "
            "VALUES('a','assigned','s','assignment','working',1,1,1,'now','now')"
        )
        conn.execute(
            "INSERT INTO provider_helper_runs(id,provider,parent_session_id,parent_role,purpose,"
            "status,started_at,created_at,updated_at) "
            "VALUES('h','test','s','ace','historic purpose','running','now','now','now')"
        )
        conn.execute(
            "INSERT INTO session_heartbeats(session_id,health,last_heartbeat_at,"
            "registered_at,updated_at) "
            "VALUES('s','alive','now','now','now')"
        )
    archive = (
        await BackupService(
            database, original / "config.yaml", backup_dir=parent / "backups"
        ).create()
    ).path
    home, record = await prepared((original, database, archive, parent))
    result = materialize_generation(home, record["transaction_id"])
    with closing(sqlite3.connect(Path(result["home"]) / "atc.db")) as conn:
        assert dict(conn.execute("SELECT id,status FROM tasks")) == {
            "pending": "blocked",
            "in_progress": "blocked",
            "done": "done",
            "cancelled": "cancelled",
        }
        assert dict(conn.execute("SELECT id,status FROM task_graphs")) == {
            "todo": "error",
            "assigned": "error",
            "in_progress": "error",
            "review": "error",
            "done": "done",
            "error": "error",
        }
        assert conn.execute("SELECT status,session_id FROM leaders").fetchone() == ("stopped", None)
        assert conn.execute("SELECT health FROM session_heartbeats").fetchone() == ("stopped",)
        assert conn.execute(
            "SELECT status,dispatch_verified,ace_reported_active,assignment_accepted,"
            "blocker_reason "
            "FROM task_assignments"
        ).fetchone() == ("failed", 0, 0, 0, "restored_home_paused")
        assert conn.execute("SELECT status,purpose FROM provider_helper_runs").fetchone() == (
            "cancelled",
            "historic purpose",
        )
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("kind", ["directory", "dangling_symlink", "file"])
async def test_existing_candidate_is_never_adopted(source, disposable_home, kind):
    from atc.backup.restored_generation import materialize_generation
    from atc.backup.review import staging_reservation

    home, record = await prepared(source)
    candidate = home.parent / (home.name + "-normal-" + record["transaction_id"])
    if kind == "directory":
        candidate.mkdir()
    elif kind == "dangling_symlink":
        candidate.symlink_to(home.parent / "missing")
    else:
        candidate.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        materialize_generation(home, record["transaction_id"])
    assert not staging_reservation(candidate).exists()


async def test_parallel_materialization_has_one_owner(source, disposable_home):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from atc.backup.restored_generation import materialize_generation

    home, record = await prepared(source)
    start = Barrier(2)

    def run():
        start.wait(timeout=5)
        try:
            return materialize_generation(home, record["transaction_id"])
        except (ValueError, OSError):
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(), range(2)))
    assert sum(result is not None for result in results) == 1


@pytest.mark.parametrize("phase", ["reservation", "database", "transformed", "receipt"])
@pytest.mark.parametrize("directory", [False, True])
async def test_real_fsync_failure_retains_blocker(
    source, disposable_home, monkeypatch, phase, directory
):
    import os
    import stat

    from atc.backup import restored_generation as module
    from atc.backup.review import guard_incomplete

    home, record = await prepared(source)
    candidate = home.parent / (home.name + "-normal-" + record["transaction_id"])
    armed = phase == "reservation"
    original = os.fsync

    def boundary(name):
        nonlocal armed
        if (phase, name) in {
            ("database", "blocker"),
            ("transformed", "database"),
            ("receipt", "paused"),
        }:
            armed = True

    def fsync(fd):
        if armed and stat.S_ISDIR(os.fstat(fd).st_mode) == directory:
            raise OSError("real fsync failure")
        original(fd)

    monkeypatch.setattr(module, "_boundary", boundary)
    monkeypatch.setattr(os, "fsync", fsync)
    with pytest.raises(OSError, match="real fsync"):
        module.materialize_generation(home, record["transaction_id"])
    with pytest.raises(ValueError):
        guard_incomplete(candidate)
