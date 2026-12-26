"""Read-only portable inventory: temporary fixtures only, never an app startup."""

from __future__ import annotations

import json
import sqlite3
import tarfile
from contextlib import closing
from io import BytesIO
from typing import TYPE_CHECKING
from unittest.mock import Mock

if TYPE_CHECKING:
    from pathlib import Path

import pytest

from atc.backup.inspection import inspect_archive
from atc.backup.service import BackupService
from atc.state.db import run_migrations


@pytest.fixture
async def archive(tmp_path: Path) -> tuple[Path, Path]:
    source = tmp_path / "source.db"
    await run_migrations(str(source))
    with closing(sqlite3.connect(source)) as conn, conn:
        conn.execute(
            "INSERT INTO projects(id,name,repo_path,created_at,updated_at) "
            "VALUES('project-id','Project','/other-user/repo','now','now')"
        )
        conn.execute(
            "INSERT INTO tower_memory(id,key,value,embedding,created_at,updated_at) "
            "VALUES('memory-id','key','value',x'0001ff','now','now')"
        )
        for scope, pid in [("global", None), ("project", "project-id")]:
            conn.execute(
                "INSERT INTO context_entries(id,scope,project_id,key,entry_type,value,"
                "position,updated_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    scope,
                    scope,
                    pid,
                    "instruction",
                    "file",
                    '"/other-user/AGENTS.md"',
                    0,
                    "test",
                    "now",
                    "now",
                ),
            )
    config = tmp_path / "config.yaml"
    config.write_text("server:\n  port: 9999\n")
    result = await BackupService(source, config, backup_dir=tmp_path / "backups").create()
    return source, result.path


def rewrite(archive: Path, tmp_path: Path, sql: str = "", **metadata: object) -> Path:
    with tarfile.open(archive) as tar:
        contents = {}
        for member in tar:
            stream = tar.extractfile(member)
            assert stream is not None
            contents[member.name] = stream.read()
    db = tmp_path / "edit.db"
    db.write_bytes(contents["atc.db"])
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.executescript(sql)
    contents["atc.db"] = db.read_bytes()
    manifest = json.loads(contents["manifest.json"])
    with closing(sqlite3.connect(db)) as conn, conn:
        manifest["schema_migrations"] = [
            r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")
        ]
        manifest["db_schema_version"] = conn.execute("PRAGMA user_version").fetchone()[0]
        manifest["entry_counts"] = {
            r[0]: conn.execute('SELECT COUNT(*) FROM "' + r[0].replace('"', '""') + '"').fetchone()[
                0
            ]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    manifest.update(metadata)
    contents["manifest.json"] = json.dumps(manifest).encode()
    result = tmp_path / "changed.atcb"
    with tarfile.open(result, "w:gz") as tar:
        for name, data in contents.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, BytesIO(data))
    return result


async def test_inspection_is_read_only(archive, tmp_path, monkeypatch):
    source, backup = archive
    home = tmp_path / "destination-home"
    home.mkdir()
    (home / "atc.db").write_bytes(b"production sentinel")
    (home / "config.yaml").write_text("do not apply config")
    monkeypatch.setenv("HOME", str(home))
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    blocked = Mock(side_effect=AssertionError("forbidden runtime/config/migration call"))
    monkeypatch.setattr("atc.state.db.run_migrations", blocked)
    monkeypatch.setattr("atc.state.db.ConnectionFactory.connect", blocked)
    monkeypatch.setattr("atc.config.load_settings", blocked)
    monkeypatch.setattr("atc.providers.registry.create_provider_runtime", blocked)
    monkeypatch.setattr("atc.providers.registry.get_provider_runtime_factory", blocked)
    monkeypatch.setattr("aiosqlite.connect", blocked)
    connect = sqlite3.connect
    connections = []

    def read_only_connect(database, *args, **kwargs):
        assert str(database).startswith("file:") and str(database).endswith("?mode=ro")
        assert ".atc-inspect-" in str(database)
        connections.append(str(database))
        return connect(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", read_only_connect)
    monkeypatch.setattr("subprocess.Popen", blocked)
    monkeypatch.setattr("socket.socket.connect", blocked)
    report = await inspect_archive(backup)
    assert report["report_version"] == 1
    assert report["schema_compatibility"]["status"] == "supported_exact_schema"
    assert report["activation_allowed"] is False
    assert report["coverage"]["policy"] == "sqlite-all-tables-v1"
    assert report["coverage"]["config"] == "reference_only_not_applied"
    assert report["tables"]["tower_memory"]["row_count"] == 1
    assert report["tables"]["projects"]["row_count"] == 1
    refs = report["external_references"]
    assert any(r["kind"] == "repository" and r["record_id"] == "project-id" for r in refs)
    assert {r["record_id"] for r in refs if r["kind"] == "context_file"} == {"global", "project"}
    assert any(
        r["kind"] == "instruction_candidate" and r["value"].endswith("/AGENTS.md") for r in refs
    )
    assert all(r["bundled"] is False and r["availability"] == "not_checked" for r in refs)
    assert before == {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    blocked.assert_not_called()
    assert connections
    with connect(source) as conn:
        assert conn.execute("SELECT id,hex(embedding) FROM tower_memory").fetchall() == [
            ("memory-id", "0001FF")
        ]
    json.dumps(report)


async def test_reference_cap_is_explicit_and_scratch_is_removed(archive, tmp_path, monkeypatch):
    _, backup = archive
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(scratch))
    monkeypatch.setattr("atc.backup.inspection._MAX_REFERENCES", 2)
    report = await inspect_archive(backup)
    assert len(report["external_references"]) == 2
    assert report["external_reference_inventory"]["total_known_references"] == 5
    assert report["external_reference_inventory"]["truncated"] is True
    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize(
    "sql,reason",
    [
        (
            "INSERT INTO schema_migrations VALUES('999_future.sql','now')",
            "unsupported_migration_ledger",
        ),
        (
            "DELETE FROM schema_migrations WHERE version='021_task_graph_completion_metadata.sql'",
            "unsupported_migration_ledger",
        ),
        ("PRAGMA user_version=99", "unsupported_user_version"),
        (
            "CREATE TABLE extension(id TEXT PRIMARY KEY, payload BLOB);"
            "INSERT INTO extension VALUES('stable-id',x'ff')",
            "unsupported_schema_catalog",
        ),
        ("ALTER TABLE projects ADD COLUMN unknown_path TEXT", "unsupported_schema_catalog"),
        ("CREATE INDEX surprise ON projects(name)", "unsupported_schema_catalog"),
    ],
)
async def test_unsupported_schema_fails_closed(archive, tmp_path, sql, reason):
    _, backup = archive
    changed = rewrite(backup, tmp_path, sql)
    before = changed.read_bytes()
    report = await inspect_archive(changed)
    assert report["schema_compatibility"]["status"] == "blocked"
    assert reason in report["schema_compatibility"]["blockers"]
    assert report["activation_allowed"] is False
    if "extension" in sql:
        assert report["tables"]["extension"]["row_count"] == 1
        assert report["tables"]["extension"]["known"] is False
    if "unknown_path" in sql:
        assert report["tables"]["projects"]["unknown_columns"] == ["unknown_path"]
    assert changed.read_bytes() == before


@pytest.mark.parametrize(
    "metadata",
    [
        {"db_schema_version": 12},
        {"schema_migrations": []},
        {"entry_counts": {}},
        {"atc_version": None},
    ],
)
async def test_untrusted_manifest_is_not_compatibility_proof(archive, tmp_path, metadata):
    _, backup = archive
    report = await inspect_archive(rewrite(backup, tmp_path, **metadata))
    assert report["schema_compatibility"]["status"] == "blocked"
    assert "manifest_metadata_mismatch" in report["schema_compatibility"]["blockers"]


@pytest.mark.parametrize(
    "sql,field",
    [
        ("UPDATE context_entries SET value=x'ff'", "context_entries.value"),
        ("UPDATE projects SET repo_path=x'ff'", "projects.repo_path"),
        ("UPDATE context_entries SET id=x'ff' WHERE id='global'", "context_entries.id"),
        ("UPDATE context_entries SET scope=x'ff'", "context_entries.scope"),
        (
            "UPDATE context_entries SET project_id=x'ff' WHERE project_id IS NOT NULL;"
            "UPDATE projects SET id=x'ff'",
            "projects.id",
        ),
        ("UPDATE context_entries SET id=NULL", "context_entries.id"),
        ("UPDATE context_entries SET value=''", "context_entries.value"),
        ("UPDATE projects SET repo_path='repo' || char(0) || 'path'", "projects.repo_path"),
    ],
)
@pytest.mark.parametrize("reference_limit", [0, 1000])
async def test_malformed_reference_fields_rejected_without_mutation(
    archive, tmp_path, monkeypatch, sql, field, reference_limit
):
    _, backup = archive
    changed = rewrite(backup, tmp_path, sql)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(scratch))
    # Validation must still run for reference rows omitted by the detail cap.
    monkeypatch.setattr("atc.backup.inspection._MAX_REFERENCES", reference_limit)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    with pytest.raises(ValueError, match=f"Invalid backup reference field {field}"):
        await inspect_archive(changed)
    assert before == {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize("count", [True, False, 1.0, "1", None, -1])
async def test_manifest_counts_require_exact_integers(archive, tmp_path, count):
    _, backup = archive
    with tarfile.open(backup) as tar:
        stream = tar.extractfile("manifest.json")
        assert stream is not None
        counts = json.load(stream)["entry_counts"]
    # True and 1.0 compare equal to the real one-row projects count; False
    # compares equal to an empty-table count. Neither is an integer contract.
    table = "projects" if count is not False else "task_assignments"
    counts[table] = count
    changed = rewrite(backup, tmp_path, entry_counts=counts)
    before = changed.read_bytes()
    report = await inspect_archive(changed)
    assert "manifest_metadata_mismatch" in report["schema_compatibility"]["blockers"]
    assert report["schema_compatibility"]["status"] == "blocked"
    assert report["activation_allowed"] is False
    json.dumps(report)
    assert changed.read_bytes() == before


async def test_invalid_archive_rejected_and_scratch_removed(tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(scratch))
    backup = tmp_path / "bad.atcb"
    with tarfile.open(backup, "w:gz") as tar:
        info = tarfile.TarInfo("../escape")
        info.size = 1
        tar.addfile(info, BytesIO(b"x"))
    with pytest.raises(ValueError, match="Invalid .atcb member"):
        await inspect_archive(backup)
    assert list(scratch.iterdir()) == []
    assert not (tmp_path / "escape").exists()
