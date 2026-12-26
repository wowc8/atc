"""Offline synthetic fixtures; no production services or external repositories."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from atc.api import app as app_module
from atc.backup import staging
from atc.backup.planning import ProjectDecision, RootMapping
from atc.backup.review import INCOMPLETE, MARKER, review_home, staging_reservation
from atc.backup.service import BackupService
from atc.state.db import run_migrations


@pytest.fixture
async def artifact(tmp_path):
    source = tmp_path / "source.db"
    await run_migrations(str(source))
    with closing(sqlite3.connect(source)) as conn, conn:
        conn.execute(
            "INSERT INTO projects(id,name,repo_path,created_at,updated_at) "
            "VALUES('p','P','/old/repo','n','n')"
        )
        conn.execute(
            "INSERT INTO projects(id,name,created_at,updated_at) VALUES('empty','E','n','n')"
        )
        conn.execute(
            "INSERT INTO sessions(id,project_id,session_type,name,status,created_at,updated_at) "
            "VALUES('s','p','ace','S','idle','n','n')"
        )
        conn.execute(
            "INSERT INTO tower_memory(id,key,value,embedding,created_at,updated_at) "
            "VALUES('m','key','/old/repo historical text',x'00ff0100','n','n')"
        )
        for i in range(1005):
            scope, pid, sid = (
                ("global", None, None)
                if i == 0
                else (("session", None, "s") if i == 1004 else ("project", "p", None))
            )
            conn.execute(
                "INSERT INTO context_entries(id,scope,project_id,session_id,key,entry_type,"
                "value,created_at,updated_at) VALUES(?,?,?,?,?,'path',?,'n','n')",
                (str(i), scope, pid, sid, str(i), json.dumps("/old/repo/file")),
            )
    config = tmp_path / "config.yaml"
    config.write_text("server:\n  port: 1234\n")
    result = await BackupService(source, config, backup_dir=tmp_path / "backups").create()
    parent = tmp_path / "offline"
    parent.mkdir(mode=0o700)
    return source, result.path, parent


def approval(archive):
    inventory = staging.inspect_staging_archive(archive)
    return staging.plan_staging(
        inventory,
        (ProjectDecision("empty", "detach"), ProjectDecision("p", "map", "/local/repo")),
        ("/local",),
        (RootMapping("/old", "/local"),),
    )


async def test_full_inventory_staging_preservation_and_permanent_review(artifact, monkeypatch):
    source, archive, parent = artifact
    before = source.read_bytes(), archive.read_bytes()
    approved = approval(archive)
    assert len(approved.artifact.inventory.contexts) == 1005
    forbidden = Mock(side_effect=AssertionError("normal runtime"))
    monkeypatch.setattr(app_module, "load_settings", forbidden)
    home = staging.stage_new_home(archive, approved, parent, "new")
    assert (home.stat().st_mode & 0o777) == 0o700
    assert not (home / INCOMPLETE).exists()
    assert not staging_reservation(home).exists()
    assert staging._sha(home / "source.db") == approved.artifact.database_sha256
    with (
        closing(sqlite3.connect(home / "source.db")) as original,
        closing(sqlite3.connect(home / "atc.db")) as working,
    ):
        tables = [
            r[0] for r in original.execute("SELECT name FROM sqlite_master WHERE type='table'")
        ]
        for table in tables:
            if table not in ("projects", "context_entries"):
                assert (
                    original.execute(f'SELECT * FROM "{table}"').fetchall()
                    == working.execute(f'SELECT * FROM "{table}"').fetchall()
                )
    audit = json.loads((home / "mapping-audit.json").read_text())
    assert audit["artifact"]["stored_ownership"][-1] is not None
    with closing(sqlite3.connect(home / "atc.db")) as conn:
        assert conn.execute("SELECT repo_path FROM projects WHERE id='p'").fetchone() == (
            "/local/repo",
        )
        assert conn.execute("SELECT value FROM context_entries WHERE id='1004'").fetchone() == (
            '"/local/repo/file"',
        )
        assert conn.execute("SELECT value,embedding FROM tower_memory").fetchone() == (
            "/old/repo historical text",
            bytes.fromhex("00ff0100"),
        )
        assert conn.execute("SELECT COUNT(*) FROM sessions").fetchone() == (1,)
    monkeypatch.setenv("ATC_HOME", str(home))
    for _ in range(2):
        with TestClient(app_module.create_app()) as client:
            assert client.get("/api/health").json()["runtime_enabled"] is False
            assert client.post("/api/tower/start").status_code == 403
    forbidden.assert_not_called()
    assert (source.read_bytes(), archive.read_bytes()) == before


@pytest.mark.parametrize(
    "boundary",
    [
        "reservation",
        "home_created",
        "incomplete",
        "source",
        "audit",
        "transforms",
        "review_marker",
        "working_database",
        "incomplete_removed",
        "complete",
    ],
)
async def test_crash_boundaries_fail_closed(artifact, monkeypatch, boundary):
    source, archive, parent = artifact
    before = source.read_bytes(), archive.read_bytes()
    approved = approval(archive)

    def crash(name):
        if name == boundary:
            raise RuntimeError("injected crash")

    monkeypatch.setattr(staging, "_boundary", crash)
    with pytest.raises(RuntimeError):
        staging.stage_new_home(archive, approved, parent, "crash")
    home = parent / "crash"
    monkeypatch.setenv("ATC_HOME", str(home))
    forbidden = Mock(side_effect=AssertionError("settings"))
    monkeypatch.setattr(app_module, "load_settings", forbidden)
    if boundary == "complete":
        with TestClient(app_module.create_app()) as client:
            assert client.get("/api/health").json()["mode"] == "review"
    else:
        with pytest.raises(ValueError, match="Incomplete"):
            app_module.create_app()
    forbidden.assert_not_called()
    if (home / "atc.db").exists():
        assert (home / MARKER).exists()
    with pytest.raises((FileExistsError, ValueError)):
        staging.stage_new_home(archive, approved, parent, "crash")
    assert (source.read_bytes(), archive.read_bytes()) == before


@pytest.mark.parametrize("kind", ["directory", "file", "symlink"])
async def test_existing_target_never_adopted(artifact, kind):
    _, archive, parent = artifact
    home = parent / "exists"
    if kind == "directory":
        home.mkdir()
        (home / "atc.db-wal").symlink_to("/missing")
    elif kind == "file":
        home.write_bytes(b"sentinel")
    else:
        home.symlink_to("/missing")
    with pytest.raises(FileExistsError):
        staging.stage_new_home(archive, approval(archive), parent, "exists")


async def test_stale_artifact_and_invalid_decisions(artifact):
    _, archive, parent = artifact
    approved = approval(archive)
    archive.write_bytes(archive.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="Stale"):
        staging.stage_new_home(archive, approved, parent, "stale")
    assert not (parent / "stale").exists()
    inventory = staging.inspect_staging_archive(archive)
    with pytest.raises(ValueError, match="every project"):
        staging.plan_staging(inventory, (), ("/local",))
    with pytest.raises(ValueError, match="collision"):
        staging.plan_staging(
            inventory,
            (
                ProjectDecision("empty", "map", "/local/Repo"),
                ProjectDecision("p", "map", "/local/repo"),
            ),
            ("/local",),
        )


@pytest.mark.parametrize("marker", [INCOMPLETE, "reservation"])
@pytest.mark.parametrize("kind", ["file", "symlink", "directory"])
def test_incomplete_presence_always_blocks_before_settings(tmp_path, monkeypatch, marker, kind):
    home = tmp_path / "home"
    home.mkdir()
    target = staging_reservation(home) if marker == "reservation" else home / marker
    if kind == "file":
        target.write_text("malformed")
    elif kind == "symlink":
        target.symlink_to("/missing")
    else:
        target.mkdir()
    monkeypatch.setenv("ATC_HOME", str(home))
    with pytest.raises(ValueError, match="Incomplete"):
        review_home()


async def test_unsupported_ownership_and_unknown_schema_preserved(artifact, tmp_path):
    source, _, parent = artifact
    for sql in [
        "UPDATE context_entries SET project_id='empty' WHERE scope='session'",
        "CREATE TABLE unknown_history(payload BLOB)",
    ]:
        copied = tmp_path / ("copy" + str(len(sql)) + ".db")
        copied.write_bytes(source.read_bytes())
        with closing(sqlite3.connect(copied)) as conn, conn:
            conn.execute(sql)
        result = await BackupService(copied, tmp_path / "absent", backup_dir=parent).create()
        before = copied.read_bytes(), result.path.read_bytes()
        with pytest.raises(ValueError):
            staging.inspect_staging_archive(result.path)
        assert (copied.read_bytes(), result.path.read_bytes()) == before
