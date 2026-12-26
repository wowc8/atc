"""Filesystem + HTTP contracts for bounded saved instruction previews."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from atc.api.context_files import MAX_CONTEXT_BYTES
from atc.api.routers import context
from atc.state import db as db_ops


@pytest.fixture
async def files_api(tmp_path, monkeypatch):
    async with db_ops.get_connection(str(tmp_path / "test.db")) as db:
        await db.executescript(db_ops._SCHEMA_SQL)
        await db.commit()
        app = FastAPI()
        app.state.db = db
        app.include_router(context.router, prefix="/api")
        staging = tmp_path / "deployments"
        staging.mkdir()
        monkeypatch.setattr(context, "_DEFAULT_STAGING_ROOT", staging)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield db, client, staging


async def project_url(db, repo: Path | str | None) -> str:
    project = await db_ops.create_project(db, "test", repo_path=str(repo) if repo else None)
    return f"/api/projects/{project.id}/context-files"


@pytest.mark.asyncio
async def test_only_saved_repo_fixed_names_and_read_only(files_api, tmp_path):
    db, client, _ = files_api
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "AGENTS.md").write_text("# Saved instructions\n<script>literal</script>")
    (repo / "secrets.txt").write_text("NEVER EXPOSE")
    (repo / "nested").mkdir()
    (repo / "nested" / "CLAUDE.md").write_text("NESTED NEVER EXPOSE")
    url = await project_url(db, repo)
    before = (repo / "AGENTS.md").stat().st_mtime_ns
    response = await client.get(url + "?path=/etc/passwd&root=/&file=secrets.txt")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "available"
    assert data["files"] == [
        {
            "name": "AGENTS.md",
            "status": "available",
            "content": "# Saved instructions\n<script>literal</script>",
        },
        {"name": "CLAUDE.md", "status": "missing", "content": None},
    ]
    assert (repo / "AGENTS.md").stat().st_mtime_ns == before
    for method in (client.post, client.put, client.delete):
        assert (await method(url)).status_code == 405
    other = tmp_path / "other"
    other.mkdir()
    (other / "AGENTS.md").write_text("Different owner")
    other_url = await project_url(db, other)
    assert (await client.get(other_url)).json()["files"][0]["content"] == "Different owner"
    assert "Different owner" not in (await client.get(url)).text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind", ["symlink", "directory", "fifo", "binary", "control", "oversize", "hardlink"]
)
async def test_unsafe_files_are_not_read(files_api, tmp_path, kind):
    db, client, _ = files_api
    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "AGENTS.md"
    secret = tmp_path / "outside"
    secret.write_text("PRIVATE OUTSIDE")
    expected = "unsupported"
    if kind == "symlink":
        target.symlink_to(secret)
        expected = "unavailable"
    elif kind == "directory":
        target.mkdir()
    elif kind == "fifo":
        os.mkfifo(target)
    elif kind == "binary":
        target.write_bytes(b"\xff\xfe")
    elif kind == "control":
        target.write_bytes(b"abc\x00private")
    elif kind == "oversize":
        target.write_bytes(b"x" * (MAX_CONTEXT_BYTES + 1))
        expected = "too_large"
    else:
        os.link(secret, target)
    data = (await client.get(await project_url(db, repo))).json()
    assert data["files"][0] == {"name": "AGENTS.md", "status": expected, "content": None}
    assert "PRIVATE OUTSIDE" not in json.dumps(data)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind", ["none", "missing", "relative", "root_link", "ancestor_link", "file"]
)
async def test_unavailable_roots(files_api, tmp_path, kind):
    db, client, _ = files_api
    actual = tmp_path / "actual"
    actual.mkdir()
    (actual / "AGENTS.md").write_text("Must not follow")
    root = tmp_path / "missing"
    if kind == "none":
        root = None
    elif kind == "relative":
        root = Path(".")
    elif kind == "root_link":
        root.symlink_to(actual, target_is_directory=True)
    elif kind == "ancestor_link":
        link = tmp_path / "link"
        link.symlink_to(tmp_path, target_is_directory=True)
        root = link / "actual"
    elif kind == "file":
        root.write_text("not a folder")
    data = (await client.get(await project_url(db, root))).json()
    assert data["status"] == "unavailable"
    assert data["files"] == []


@pytest.mark.asyncio
async def test_empty_and_exact_byte_limit(files_api, tmp_path):
    db, client, _ = files_api
    (tmp_path / "AGENTS.md").write_bytes(b"")
    (tmp_path / "CLAUDE.md").write_bytes(b"x" * MAX_CONTEXT_BYTES)
    data = (await client.get(await project_url(db, tmp_path))).json()
    assert [file["status"] for file in data["files"]] == ["available", "available"]
    assert data["files"][0]["content"] == ""
    assert len(data["files"][1]["content"]) == MAX_CONTEXT_BYTES


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["tower", "ace", "manager"])
async def test_deployed_identity_and_manifest(files_api, role):
    db, client, staging = files_api
    project = await db_ops.create_project(db, "test")
    session = await db_ops.create_session(db, project.id, role, "test")
    identity = session.id
    if role == "manager":
        leader = await db_ops.create_leader(db, project.id)
        await db.execute("UPDATE leaders SET session_id = ? WHERE id = ?", (session.id, leader.id))
        await db.commit()
        identity = leader.id
        assert identity != session.id
    root = staging / identity
    root.mkdir()
    (root / "AGENTS.md").write_text(f"Saved {role}")
    manifest = root / ".manifest.json"
    url = f"/api/sessions/{session.id}/context-files"
    assert (await client.get(url)).json()["status"] == "unavailable"
    manifest.write_text(json.dumps({"session_id": "wrong-owner", "session_type": role}))
    assert (await client.get(url)).json()["status"] == "unavailable"
    manifest.write_text(json.dumps({"session_id": identity, "session_type": "wrong-role"}))
    assert (await client.get(url)).json()["status"] == "unavailable"
    # Paths in the manifest are deliberately ignored, never used as a read allowlist.
    manifest.write_text(
        json.dumps({"session_id": identity, "session_type": role, "files": ["/etc/passwd"]})
    )
    data = (await client.get(url)).json()
    assert data["files"][0]["content"] == f"Saved {role}"
    assert [file["name"] for file in data["files"]] == ["AGENTS.md", "CLAUDE.md"]
    manifest.unlink()
    elsewhere = staging / "outside.json"
    elsewhere.write_text(json.dumps({"session_id": identity, "session_type": role}))
    manifest.symlink_to(elsewhere)
    assert (await client.get(url)).json()["status"] == "unavailable"


@pytest.mark.asyncio
async def test_unknown_remote_and_unmapped_leader(files_api):
    db, client, _ = files_api
    assert (await client.get("/api/projects/unknown/context-files")).status_code == 404
    assert (await client.get("/api/sessions/unknown/context-files")).status_code == 404
    project = await db_ops.create_project(db, "test")
    leader = await db_ops.create_session(db, project.id, "manager", "unmapped")
    assert (await client.get(f"/api/sessions/{leader.id}/context-files")).json()[
        "status"
    ] == "unavailable"
    remote = await db_ops.create_session(db, project.id, "ace", "remote", host="ssh-host")
    assert (await client.get(f"/api/sessions/{remote.id}/context-files")).json()[
        "status"
    ] == "unavailable"


@pytest.mark.asyncio
async def test_unreadable_file_is_unavailable(files_api, tmp_path):
    db, client, _ = files_api
    target = tmp_path / "AGENTS.md"
    target.write_text("Private unreadable content")
    target.chmod(0)
    try:
        data = (await client.get(await project_url(db, tmp_path))).json()
        assert data["files"][0]["status"] == "unavailable"
        assert data["files"][0]["content"] is None
    finally:
        target.chmod(0o600)


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", ["null", "[]", "invalid", "{" * 2000])
async def test_malformed_manifest_fails_closed(files_api, payload):
    db, client, staging = files_api
    project = await db_ops.create_project(db, "test")
    session = await db_ops.create_session(db, project.id, "ace", "test")
    root = staging / session.id
    root.mkdir()
    (root / "AGENTS.md").write_text("Unverified content")
    (root / ".manifest.json").write_text(payload)
    data = (await client.get(f"/api/sessions/{session.id}/context-files")).json()
    assert data["status"] == "unavailable"
    assert data["files"] == []


@pytest.mark.asyncio
async def test_file_replaced_with_symlink_at_open_fails_closed(files_api, tmp_path, monkeypatch):
    db, client, _ = files_api
    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "AGENTS.md"
    target.write_text("Original instructions")
    outside = tmp_path / "private"
    outside.write_text("PRIVATE OUTSIDE")
    original_open = os.open

    def racing_open(path, flags, mode=0o777, *, dir_fd=None):
        if path == "AGENTS.md" and dir_fd is not None:
            target.unlink()
            target.symlink_to(outside)
        return original_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", racing_open)
    data = (await client.get(await project_url(db, repo))).json()
    assert data["files"][0]["status"] == "unavailable"
    assert "PRIVATE OUTSIDE" not in json.dumps(data)
