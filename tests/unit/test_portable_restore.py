"""CLI integration with #364; disposable homes, databases, and loopback ports only."""

from __future__ import annotations

import copy
import json
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import tarfile
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock
from urllib.error import URLError
from urllib.request import Request, urlopen

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from atc.backup.portable import _load, approval_document, restore_approved
from atc.backup.service import BackupService
from atc.state.db import run_migrations


@pytest.fixture
async def source(tmp_path):
    home = tmp_path / "alice-source"
    home.mkdir()
    db = home / "atc.db"
    await run_migrations(str(db))
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "INSERT INTO projects(id,name,repo_path,created_at,updated_at) "
            "VALUES('p','Project','/old/repo','now','now')"
        )
        conn.execute(
            "INSERT INTO sessions(id,project_id,session_type,name,status,host,tmux_session,"
            "tmux_pane,auto_accept,created_at,updated_at) "
            "VALUES('s','p','ace','Ace','working','alice-host','atc','%9',1,'now','now')"
        )
        conn.execute(
            "INSERT INTO tower_memory(id,key,value,embedding,created_at,updated_at) "
            "VALUES('m','memory','historical text',x'00ff01','now','now')"
        )
        for scope, pid, sid in [
            ("global", None, None),
            ("project", "p", None),
            ("session", None, "s"),
        ]:
            conn.execute(
                "INSERT INTO context_entries(id,scope,project_id,session_id,key,entry_type,value,"
                "created_at,updated_at) VALUES(?,?,?,?,?,'path',?,'now','now')",
                (scope, scope, pid, sid, "instructions", json.dumps("/old/repo/instructions.md")),
            )
        conn.execute(
            "INSERT INTO config(key,value,updated_at) VALUES('runtime_secret','keep-private','now')"
        )
    config = home / "config.yaml"
    config.write_text("tower:\n  auto_start: true\n")
    archive = (await BackupService(db, config, backup_dir=home / "backups").create()).path
    parent = tmp_path / "offline"
    parent.mkdir(mode=0o700)
    return home, db, archive, parent


def request(detach=True):
    return {
        "projects": {"p": None if detach else "/local/repo"},
        "roots": [] if detach else ["/local"],
        "root_mappings": [] if detach else [["/old", "/local"]],
    }


def snapshot(home):
    return {str(p.relative_to(home)): p.read_bytes() for p in home.rglob("*") if p.is_file()}


async def test_integrated_readonly_review_zero_runtime_and_source_preservation(source, monkeypatch):
    home, _, archive, parent = source
    before = snapshot(home)
    approved = approval_document(archive, request(False))
    from atc.api import app as app_module

    forbidden = Mock(side_effect=AssertionError("runtime/config/spawn entered"))
    for target in (
        "atc.api.app.load_settings",
        "atc.api.app.run_migrations",
        "atc.api.app.init_sentry",
        "atc.providers.registry.create_provider_runtime",
        "atc.providers.registry.get_provider_runtime_factory",
        "atc.state.db.ConnectionFactory.connect",
        "aiosqlite.connect",
        "subprocess.Popen",
        "os.system",
    ):
        monkeypatch.setattr(target, forbidden)
    destination = restore_approved(archive, parent / "bob", approved)
    with tarfile.open(archive) as tar:
        assert (destination / "source.db").read_bytes() == tar.extractfile("atc.db").read()
    with closing(sqlite3.connect(destination / "atc.db")) as conn:
        assert conn.execute("SELECT repo_path FROM projects").fetchone() == ("/local/repo",)
        assert conn.execute(
            "SELECT value FROM context_entries WHERE scope='session'"
        ).fetchone() == ('"/local/repo/instructions.md"',)
        # The single staging engine preserves runtime identities as INERT history, not resets.
        assert conn.execute("SELECT tmux_pane,status FROM sessions").fetchone() == ("%9", "working")
    monkeypatch.setenv("ATC_HOME", str(destination))
    staged = snapshot(destination)
    identities = []
    for _ in range(2):
        with TestClient(app_module.create_app()) as client:
            data = client.get("/api/review").json()
            identities.append(data["health"])
            assert data["health"]["runtime_enabled"] is False
            assert data["activation_allowed"] is False
            assert data["projects"] == [
                {"id": "p", "name": "Project", "repository_availability": "not_checked"}
            ]
            assert {r["scope"] for r in data["context"]} == {"global", "project", "session"}
            assert all(r["availability"] == "external_not_checked" for r in data["context"])
            assert "keep-private" not in json.dumps(data)
            assert "instructions.md" not in json.dumps(data)
            for method in ["POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE", "CONNECT"]:
                for path in [
                    "/api/review",
                    "/api/projects",
                    "/api/tower/start",
                    "/api/backup/restore",
                ]:
                    assert client.request(method, path).status_code == 403
            with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws"):
                pass
    assert identities[0]["generation"] == identities[1]["generation"]
    assert identities[0]["boot_id"] != identities[1]["boot_id"]
    forbidden.assert_not_called()
    assert snapshot(destination) == staged
    assert snapshot(home) == before


@pytest.mark.parametrize("fault", ["artifact", "decision", "digest", "version", "policy"])
async def test_stale_or_modified_approval_creates_nothing(source, fault):
    _, _, archive, parent = source
    document = approval_document(archive, request())
    if fault == "artifact":
        archive.write_bytes(archive.read_bytes() + b"changed")
    elif fault == "decision":
        document["request"]["projects"]["p"] = "/new/repo"
        document["request"]["roots"] = ["/new"]
    elif fault == "digest":
        document["approval"]["approval_sha256"] = "wrong"
    elif fault == "version":
        document["version"] = True
    else:
        document["approval"]["policy_version"] = True
    with pytest.raises(ValueError):
        restore_approved(archive, parent / "rejected", document)
    assert not (parent / "rejected").exists()
    assert not list(parent.iterdir())


@pytest.mark.parametrize("projects", [{}, {"unknown": None}, {"p": 1}, {"p": "relative"}])
async def test_explicit_decisions_required(source, projects):
    _, _, archive, _ = source
    data = request()
    data["projects"] = projects
    with pytest.raises(ValueError):
        approval_document(archive, data)


async def test_library_delegation_and_duplicate_json_rejected(source, tmp_path, monkeypatch):
    _, _, archive, parent = source
    data = approval_document(archive, request())
    original = copy.deepcopy(data)
    stage = Mock(return_value=parent / "new")
    monkeypatch.setattr("atc.backup.portable.stage_new_home", stage)
    assert restore_approved(archive, parent / "new", data) == parent / "new"
    stage.assert_called_once()
    assert stage.call_args.args[1].approval_sha256 == data["approval"]["approval_sha256"]
    assert data == original
    duplicate = tmp_path / "duplicate.json"
    duplicate.write_text('{"p": null, "p": "/new"}')
    with pytest.raises(ValueError, match="Duplicate"):
        _load(duplicate)


async def test_real_cli_inventory_plan_restore_and_isolated_review(source, tmp_path):
    home, _, archive, parent = source
    source_before = snapshot(home)
    os_home = tmp_path / "isolated-os-home"
    os_home.mkdir()
    (os_home / "config.yaml").write_text("sentinel: untouched\n")
    # Every child interpreter fails on any attempt to spawn a runtime descendant.
    instrumentation = tmp_path / "instrumentation"
    instrumentation.mkdir()
    spawn_log = tmp_path / "forbidden-spawns.log"
    (instrumentation / "sitecustomize.py").write_text(
        "import os, sys\n"
        "def guard(event, args):\n"
        "    if event in ('subprocess.Popen','os.system','os.posix_spawn','os.fork','os.exec'):\n"
        "        with open(os.environ['SPAWN_LOG'], 'a') as f: f.write(event + '\\n')\n"
        "        raise RuntimeError('unexpected child process')\n"
        "sys.addaudithook(guard)\n"
        "with open(os.environ['AUDIT_READY'], 'a') as f: f.write('ready\\n')\n"
    )
    ready = tmp_path / "audit-ready.log"
    env = {
        **os.environ,
        "HOME": str(os_home),
        "ATC_HOME": str(os_home),
        "PYTHONPATH": os.pathsep.join(
            [str(instrumentation), str(Path(__file__).resolve().parents[2] / "src")]
        ),
        "SPAWN_LOG": str(spawn_log),
        "AUDIT_READY": str(ready),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    cli = [sys.executable, "-m", "atc.backup.portable"]

    def run(*args):
        result = subprocess.run(
            cli + list(args), cwd=os_home, env=env, capture_output=True, text=True
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    inventory = run("inventory", str(archive))
    assert len(inventory["inventory"]["contexts"]) == 3
    decisions = tmp_path / "projects.json"
    decisions.write_text('{"p": "/local/repo"}')
    approved = run(
        "plan",
        str(archive),
        "--projects",
        str(decisions),
        "--root",
        "/local",
        "--map-root",
        "/old",
        "/local",
    )
    approval_file = tmp_path / "approval.json"
    approval_file.write_text(json.dumps(approved))
    destination = parent / "real-cli"
    result = run(
        "restore", str(archive), "--destination", str(destination), "--approval", str(approval_file)
    )
    assert result["state"] == "paused_review"
    assert result["activation_allowed"] is False
    staged = snapshot(destination)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        cli + ["review", "--home", str(destination), "--port", str(port)],
        cwd=os_home,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 15
        while True:
            try:
                with urlopen(f"http://127.0.0.1:{port}/api/review", timeout=0.2) as response:
                    report = json.load(response)
                break
            except URLError:
                if process.poll() is not None or time.monotonic() > deadline:
                    pytest.fail("Owned review process did not become ready")
                time.sleep(0.02)
        assert len(report["context"]) == 3
        assert report["projects"][0]["repository_availability"] == "not_checked"
        assert report["health"]["runtime_enabled"] is False
        from urllib.error import HTTPError

        with pytest.raises(HTTPError) as denied:
            urlopen(Request(f"http://127.0.0.1:{port}/api/projects", data=b"{}", method="POST"))
        assert denied.value.code == 403
    finally:
        process.terminate()
        try:
            _, errors = process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            _, errors = process.communicate(timeout=5)
    assert process.returncode in (0, -signal.SIGTERM), errors
    assert len(ready.read_text().splitlines()) == 4
    assert not spawn_log.exists()
    assert snapshot(destination) == staged
    assert snapshot(home) == source_before
    assert (os_home / "config.yaml").read_text() == "sentinel: untouched\n"


async def test_cli_unsafe_review_port_rejected(source):
    _, _, archive, parent = source
    destination = restore_approved(archive, parent / "new", approval_document(archive, request()))
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "atc.backup.portable",
            "review",
            "--home",
            str(destination),
            "--port",
            "8420",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert "never desktop port 8420" in result.stderr
