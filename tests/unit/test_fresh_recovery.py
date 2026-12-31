"""Fresh exclusion permits a NEW paused copy, never old custody reconstruction."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from atc.backup.fresh_recovery import POLICY, paused_policy, prepare_fresh_source
from atc.core.home_ownership import HomeLease
from tests.fixtures.fresh_recovery_fixture import provision


def snapshot(home: Path) -> dict[str, bytes]:
    return {str(p.relative_to(home)): p.read_bytes() for p in home.rglob("*") if p.is_file()}


@pytest.mark.parametrize("history", [False, True])
async def test_cli_to_new_normal_paused_home(tmp_path, monkeypatch, history):
    source, destination = await provision(tmp_path, history=history)
    before = snapshot(source), snapshot(destination)
    output = tmp_path / "fresh"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "atc.server_main",
            "--recovery-fresh-source",
            "--source",
            str(source),
            "--output",
            str(output),
            "--operation",
            "operation",
            "--transaction",
            "transaction",
            "--confirm-discard-destination",
        ],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    receipt = json.loads(result.stdout)
    assert receipt["agents_paused"] is True
    assert receipt["auto_resume"] is False
    assert paused_policy(output)
    assert (snapshot(source), snapshot(destination)) == before
    assert not (output / ".atc-staging-incomplete.json").exists()
    assert not (tmp_path / ".atc-stage-fresh.json").exists()
    assert not (output / "config.yaml").exists()

    # Actual normal factory/health seam, not a replacement lease or replay.
    from atc.api.app import create_app
    from atc.config import Settings

    monkeypatch.setenv("ATC_HOME", str(output))
    # The original OS-home blocker remains authoritative. Native fresh selection
    # launches only its NEW child with HOME=output, not an exemption in this guard.
    from atc.backup.review import guard_maintenance_intent

    monkeypatch.setenv("HOME", str(source))
    with pytest.raises(ValueError, match="maintenance_recovery_required"):
        guard_maintenance_intent(output)
    monkeypatch.setenv("HOME", str(output))
    app = create_app(Settings(database={"path": str(output / "atc.db")}))
    try:
        assert app.state.agents_paused is True
        with TestClient(app) as client:
            health = client.get("/api/health")
            assert health.status_code == 200
            assert health.json()["status"] in ("ok", "degraded")
            assert app.state.agents_paused is True
    finally:
        app.state.home_lease.close()
    # Policy survives ordinary close/reopen, not just first construction.
    assert paused_policy(output)
    lease = HomeLease(output)
    lease.close()


@pytest.mark.parametrize(
    "confirmed,operation,transaction",
    [
        (False, "operation", "transaction"),
        (True, "wrong", "transaction"),
        (True, "operation", "wrong"),
    ],
)
async def test_consent_and_exact_binding(tmp_path, confirmed, operation, transaction):
    source, destination = await provision(tmp_path)
    before = snapshot(source), snapshot(destination)
    with pytest.raises(ValueError):
        prepare_fresh_source(
            source, tmp_path / "fresh", operation, transaction, confirmed=confirmed
        )
    assert not (tmp_path / "fresh").exists()
    assert (snapshot(source), snapshot(destination)) == before


@pytest.mark.parametrize("held", ["source", "destination"])
async def test_existing_owner_refused(tmp_path, held):
    source, destination = await provision(tmp_path)
    # Source has old unresolved intent; ordinary lease refusal remains intact.
    # Destination fixture has no maintenance intent and can take a normal lease.
    home = source if held == "source" else destination
    import fcntl

    fd = os.open(tmp_path / (".atc-backend-" + home.name + ".lock"), os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(ValueError, match="still_owned"):
            prepare_fresh_source(
                source, tmp_path / "fresh", "operation", "transaction", confirmed=True
            )
    finally:
        os.close(fd)
    assert not (tmp_path / "fresh").exists()


@pytest.mark.parametrize("location", ["source", "destination", "checkpoint"])
async def test_runtime_rows_never_adopted(tmp_path, location):
    source, destination = await provision(tmp_path)
    saved = source / ".atc/native-checkpoint"
    path = (
        saved / "database"
        if location == "checkpoint"
        else (source if location == "source" else destination) / "atc.db"
    )
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO sessions "
            "(id, project_id, name, session_type, status, created_at, updated_at) "
            "VALUES ('unknown', 'project', 'unknown', 'ace', 'idle', 'now', 'now')"
        )
    if location == "checkpoint":
        manifest = json.loads((saved / "complete.json").read_bytes())
        data = path.read_bytes()
        manifest["entries"][0].update(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
        (saved / "complete.json").write_text(json.dumps(manifest))
    before = snapshot(source), snapshot(destination)
    with pytest.raises(ValueError, match="runtime_ambiguous"):
        prepare_fresh_source(source, tmp_path / "fresh", "operation", "transaction", confirmed=True)
    assert (snapshot(source), snapshot(destination)) == before
    if location == "checkpoint":
        assert (tmp_path / "fresh/.atc-staging-incomplete.json").exists()
        assert (tmp_path / ".atc-stage-fresh.json").exists()


@pytest.mark.parametrize(
    "fault", ["digest", "sidecar", "symlink", "missing_lock", "existing_output"]
)
async def test_ambiguous_evidence_refused(tmp_path, fault):
    source, _ = await provision(tmp_path)
    output = tmp_path / "fresh"
    if fault == "digest":
        with (source / ".atc/native-checkpoint/database").open("ab") as stream:
            stream.write(b"changed")
    elif fault == "sidecar":
        (source / "atc.db-wal").touch()
    elif fault == "symlink":
        metadata = source / ".atc"
        metadata.rename(source / "real-metadata")
        metadata.symlink_to(source / "real-metadata", target_is_directory=True)
    elif fault == "missing_lock":
        (tmp_path / ".atc-backend-source.lock").unlink()
    else:
        output.mkdir()
    with pytest.raises((ValueError, OSError)):
        prepare_fresh_source(source, output, "operation", "transaction", confirmed=True)
    assert not (output / POLICY).exists()


async def test_late_failure_blocks_retry(tmp_path, monkeypatch):
    import atc.backup.fresh_recovery as recovery

    source, destination = await provision(tmp_path)
    before = snapshot(source), snapshot(destination)

    def fail(_home):
        raise OSError("simulated offline write failure")

    monkeypatch.setattr(recovery, "_pause_database", fail)
    with pytest.raises(OSError):
        prepare_fresh_source(source, tmp_path / "fresh", "operation", "transaction", confirmed=True)
    assert (tmp_path / "fresh/.atc-staging-incomplete.json").exists()
    assert (tmp_path / ".atc-stage-fresh.json").exists()
    with pytest.raises(ValueError, match="output_exists"):
        prepare_fresh_source(source, tmp_path / "fresh", "operation", "transaction", confirmed=True)
    assert (snapshot(source), snapshot(destination)) == before


async def test_invalid_pause_policy_fails_closed(tmp_path):
    (tmp_path / ".atc").mkdir()
    (tmp_path / POLICY).write_text('{"agents_paused":false}')
    with pytest.raises(ValueError, match="policy_invalid"):
        paused_policy(tmp_path)
