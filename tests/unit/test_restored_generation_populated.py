"""Populated offline preservation contract; reference paths are never accessed."""

from __future__ import annotations

import copy
import json
import sqlite3
import tarfile
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from atc.backup.activation import activation_plan, prepare_activation
from atc.backup.planning import ProjectDecision, RootMapping
from atc.backup.restored_generation import materialize_generation
from atc.backup.service import BackupService
from atc.backup.staging import inspect_staging_archive, plan_staging, stage_new_home
from atc.state.db import run_migrations


def rows(path):
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        result = {}
        for table in tables:
            columns = list(db.execute(f'PRAGMA table_info("{table}")'))
            order = ",".join(str(i + 1) for i in range(len(columns)))
            result[table] = [
                dict(r) for r in db.execute(f'SELECT * FROM "{table}" ORDER BY {order}')
            ]
        return result


def snapshot(home):
    return {str(p.relative_to(home)): p.read_bytes() for p in home.rglob("*") if p.is_file()}


def populate(db):
    def insert(table, **overrides):
        # Fill *every* column, including optional history, with nondefault data.
        # Overrides express ownership, valid lifecycle states and typed content.
        values = {}
        for _, name, kind, *_ in db.execute(f'PRAGMA table_info("{table}")'):
            values[name] = (
                7
                if "INT" in kind
                else 0.37
                if "REAL" in kind
                else bytes.fromhex("00ff010080")
                if "BLOB" in kind
                else f"historic:{table}:{name}"
            )
        values.update(overrides)
        names = ",".join(f'"{key}"' for key in values)
        db.execute(
            f'INSERT INTO "{table}" ({names}) VALUES ({",".join("?" for _ in values)})',
            tuple(values.values()),
        )

    for pid, repo in (("p", "/old/repo"), ("q", None)):
        insert("projects", id=pid, name=pid, repo_path=repo, status="active")
        insert("leaders", id=pid, project_id=pid, session_id=pid, status="managing")
        for status in ("working", "completed", "cancelled", "error", "disconnected"):
            sid = pid if status == "working" else f"{pid}-{status}"
            insert(
                "sessions",
                id=sid,
                project_id=pid,
                session_type="ace",
                status=status,
                scope_type="project",
                scope_id=pid,
                alternate_on=1,
                auto_accept=1,
            )
        insert("session_heartbeats", session_id=pid, health="alive")
        for status in ("pending", "in_progress", "done", "cancelled"):
            insert(
                "tasks",
                id=f"{pid}-{status}",
                project_id=pid,
                leader_id=pid,
                parent_task_id=f"{pid}-done",
                status=status,
                assigned_to=pid,
            )
        for status in ("todo", "assigned", "in_progress", "review", "done", "error"):
            gid = f"{pid}-{status}"
            insert(
                "task_graphs",
                id=gid,
                project_id=pid,
                status=status,
                assigned_ace_id=pid,
                dependencies='["historic-dependency"]',
            )
        for status in ("assigned", "working", "done", "failed"):
            insert(
                "task_assignments",
                id=f"{pid}-{status}",
                task_graph_id=f"{pid}-assigned",
                ace_session_id=pid,
                assignment_id=f"delivery-{pid}-{status}",
                status=status,
                dispatch_verified=1,
                ace_reported_active=1,
                assignment_accepted=1,
                startup_readiness_state="input_ready",
                dispatch_delivery_state="submitted",
                artifact_ready=1,
                artifact_path="/old/repo/artifact.json",
            )
        for status in ("requested", "running", "completed", "failed", "cancelled"):
            hid = f"{pid}-{status}"
            insert(
                "provider_helper_runs",
                id=hid,
                parent_session_id=pid,
                parent_role="ace",
                project_id=pid,
                status=status,
                visibility="full",
                metadata_json='{"bytes":"ff"}',
            )
            insert("provider_helper_events", id=hid, helper_run_id=hid, payload_json='{"x":7}')
        for status in ("running", "passed", "failed"):
            rid = f"{pid}-{status}"
            insert("github_prs", id=rid, project_id=pid, number=len(rid), qa_status=status)
            insert("qa_loop_runs", id=rid, project_id=pid, pr_id=rid, status=status)
        for scope, owner, session in (("project", pid, None), ("session", None, pid)):
            for kind, value in (
                ("path", json.dumps("/old/repo/instructions.md")),
                ("text", json.dumps("Keep /old/repo historical text")),
                ("json", '{"path":"/old/repo/complex"}'),
            ):
                insert(
                    "context_entries",
                    id=f"{pid}-{scope}-{kind}",
                    scope=scope,
                    project_id=owner,
                    session_id=session,
                    key=kind,
                    entry_type=kind,
                    value=value,
                    restricted=1,
                    position=19,
                    updated_by="human",
                )
        insert(
            "tower_memory",
            id=pid,
            key=f"memory-{pid}",
            project_id=pid,
            value="quartz /old/repo historical memory",
        )
        insert("ace_stm", id=pid, session_id=pid)
        insert("project_budgets", project_id=pid)
        insert(
            "usage_events",
            id=pid,
            project_id=pid,
            session_id=pid,
            provider="codex",
            raw_usage_json='{"tokens":123}',
            source_file="/old/machine/session.jsonl",
        )
        insert("usage_source_offsets", provider="codex", source_key=f"/old/machine/{pid}.jsonl")
    for status in ("running", "done", "error"):
        insert(
            "memory_consolidation_runs",
            id=status,
            status=status,
            finished_at=None if status == "running" else "historic-finish",
        )
    for status in ("accepted", "queued", "submitted", "confirmed", "blocked", "failed"):
        insert(
            "orchestration_operations",
            operation_id=status,
            operation_type="spawn_ace",
            session_id="p",
            status=status,
            request_payload='{"historical":true}',
            response_payload=json.dumps({"request_status": status, "session": {"id": "p"}}),
        )
    insert(
        "context_entries",
        id="global-path",
        scope="global",
        project_id=None,
        session_id=None,
        key="global",
        entry_type="path",
        value=json.dumps("/old/repo/global.md"),
        restricted=1,
        updated_by="human",
    )
    insert(
        "tower_memory",
        id="global",
        key="global-memory",
        project_id=None,
        value="quartz global /old/repo memory",
    )
    for table in ("app_events", "failure_logs", "notifications"):
        insert(table, id=table, project_id="q")
    insert("backup_log", id="backup", status="completed")
    insert(
        "feature_flags",
        id="flag",
        key="historical-feature",
        enabled=1,
        metadata='{"config_like":"preserve as data"}',
    )
    for key in ("runtime_secret", "tower.auto_start", "token_tracker.codex_enabled"):
        insert("config", key=key, value="true")
    db.execute(
        "INSERT INTO tower_memory_fts(memory_id,key,value) SELECT id,key,value FROM tower_memory"
    )


@pytest.mark.parametrize("detach_null", [True, False])
async def test_populated_exact_restore_policy(tmp_path, monkeypatch, detach_null):
    original = tmp_path / "original"
    original.mkdir()
    monkeypatch.setenv("HOME", str(original))
    monkeypatch.setenv("ATC_HOME", str(original))
    database = original / "atc.db"
    await run_migrations(str(database))
    with closing(sqlite3.connect(database)) as db, db:
        populate(db)
        if not detach_null:
            db.execute("UPDATE projects SET repo_path='/old/other' WHERE id='q'")
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    with closing(sqlite3.connect(database)) as db:
        db.execute("PRAGMA journal_mode=DELETE")
    config = original / "config.yaml"
    config.write_text("tower:\n  auto_start: true\ntoken_tracker:\n  codex_enabled: true\n")
    (original / "unbundled-external.txt").write_bytes(b"external synthetic sentinel")
    archive = (await BackupService(database, config, backup_dir=original / "backups").create()).path
    original_bytes = snapshot(original)
    expected = rows(database)
    parent = tmp_path / "offline"
    parent.mkdir(mode=0o700)
    approval = plan_staging(
        inspect_staging_archive(archive),
        (ProjectDecision("p", "map", "/local/repo"), ProjectDecision("q", "detach")),
        ("/local",),
        (RootMapping("/old", "/local"),),
    )
    home = stage_new_home(archive, approval, parent, "review")
    with tarfile.open(archive) as bundle:
        assert set(bundle.getnames()) <= {"atc.db", "config.yaml", "manifest.json"}
        assert (home / "source.db").read_bytes() == bundle.extractfile("atc.db").read()
    assert rows(home / "source.db") == expected
    # These are the ONLY allowed archive -> review field differences.
    for row in expected["projects"]:
        row["repo_path"] = "/local/repo" if row["id"] == "p" else None
    for row in expected["context_entries"]:
        if row["entry_type"] == "path" and not row["id"].startswith("q-"):
            row["value"] = row["value"].replace("/old/", "/local/")
    assert rows(home / "atc.db") == expected

    from atc.api import app as app_module

    forbidden = Mock(side_effect=AssertionError("runtime entry forbidden"))
    for target in (
        "atc.api.app.load_settings",
        "atc.api.app.run_migrations",
        "atc.providers.registry.create_provider_runtime",
        "subprocess.Popen",
        "atc.session.reconnect.reconnect_all",
    ):
        monkeypatch.setattr(target, forbidden)
    monkeypatch.setenv("ATC_HOME", str(home))
    review_bytes = snapshot(home)
    with TestClient(app_module.create_app()) as client:
        assert client.get("/api/health").json()["runtime_enabled"] is False
        assert client.post("/api/tower/start").status_code == 403
        data = client.get("/api/review").json()
        assert all(
            c["availability"]
            == ("external_not_checked" if c["entry_type"] == "path" else "stored_in_database")
            for c in data["context"]
        )
    assert snapshot(home) == review_bytes
    record = prepare_activation(home, activation_plan(home))
    prepared_bytes = snapshot(home)
    receipt = materialize_generation(home, record["transaction_id"])
    candidate = Path(receipt["home"])
    # Exact allowed review -> generation changes. Everything else, including
    # every BLOB, timestamp, domain ID, helper event and FTS shadow row, is equal.
    generation = copy.deepcopy(expected)
    for row in generation["sessions"]:
        if row["status"] == "working":
            row["status"] = "disconnected"
        row.update(host=None, tmux_session=None, tmux_pane=None, alternate_on=0, auto_accept=0)
    for row in generation["leaders"]:
        row.update(status="stopped", session_id=None)
    for row in generation["session_heartbeats"]:
        row["health"] = "stopped"
    for row in generation["tasks"]:
        if row["status"] in ("pending", "in_progress"):
            row.update(status="blocked", assigned_to=None)
    for row in generation["task_graphs"]:
        if row["status"] not in ("done", "error"):
            row.update(status="error", assigned_ace_id=None)
    for row in generation["task_assignments"]:
        if row["status"] not in ("done", "failed"):
            row.update(
                status="failed",
                dispatch_verified=0,
                ace_reported_active=0,
                assignment_accepted=0,
                startup_readiness_state="interrupted",
                dispatch_delivery_state="interrupted",
                blocker_reason="restored_home_paused",
            )
    for row in generation["provider_helper_runs"]:
        if row["status"] in ("requested", "running"):
            row["status"] = "cancelled"
    for table, status in (("qa_loop_runs", "failed"), ("memory_consolidation_runs", "error")):
        for row in generation[table]:
            if row["status"] == "running":
                row["status"] = status
    generation["config"] = []
    assert rows(candidate / "atc.db") == generation
    assert all(generation[table] for table in generation if table != "config")
    with closing(sqlite3.connect(candidate / "atc.db")) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA quick_check").fetchall() == [("ok",)]
        assert set(
            db.execute(
                "SELECT memory_id FROM tower_memory_fts WHERE tower_memory_fts MATCH 'quartz'"
            )
        ) == {("p",), ("q",), ("global",)}
    assert {p.name for p in candidate.iterdir()} == {
        "atc.db",
        ".atc-staging-incomplete.json",
        "generation-receipt.json",
    }
    assert not (candidate / "config.yaml").exists()
    assert receipt["runtime_enabled"] is False
    assert receipt["auto_resume"] is False
    for selected in (home, candidate):
        monkeypatch.setenv("ATC_HOME", str(selected))
        with pytest.raises(ValueError):
            app_module.create_app()
    forbidden.assert_not_called()
    assert snapshot(home) == prepared_bytes
    assert snapshot(original) == original_bytes
