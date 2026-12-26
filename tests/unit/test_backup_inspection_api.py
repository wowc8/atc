"""Read-only Settings bridge uses the existing exact-schema offline inspector."""

from __future__ import annotations

import json
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.unit.test_portable_restore import snapshot
from tests.unit.test_portable_restore import source as source


def client():
    from atc.api.routers.backup import router

    app = FastAPI()
    app.include_router(router, prefix="/api/backup")
    return TestClient(app)


async def test_real_inventory_is_redacted_and_no_home_or_source_writes(
    source, tmp_path, monkeypatch
):
    home, _, archive, _ = source
    os_home = tmp_path / "os-home"
    os_home.mkdir()
    monkeypatch.setenv("HOME", str(os_home))
    monkeypatch.setenv("ATC_HOME", str(os_home))
    before = snapshot(tmp_path)
    forbidden = Mock(side_effect=AssertionError("runtime/staging entered"))
    for target in (
        "atc.backup.staging.stage_new_home",
        "atc.backup.portable.restore_approved",
        "atc.config.load_settings",
        "subprocess.Popen",
        "atc.state.db.run_migrations",
    ):
        monkeypatch.setattr(target, forbidden)
    with client() as api:
        response = api.post("/api/backup/inspect", json={"path": str(archive)})
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["version"] == 1
        assert data["state"] == "inventory_review"
        assert data["activation_allowed"] is False
        assert data["staging_allowed"] is False
        assert data["projects"] == [{"project_id": "p", "original_repo_path": "/old/repo"}]
        assert data["context_count"] == 3
        assert len(data["archive_sha256"]) == len(data["database_sha256"]) == 64
        assert "keep-private" not in json.dumps(data)
        assert "instructions.md" not in json.dumps(data)
        assert api.post("/api/backup/restore", json={"path": str(archive)}).status_code == 409
        assert api.post("/api/backup/activate", json={}).status_code == 404
    forbidden.assert_not_called()
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize(
    "kind", ["relative", "missing", "symlink", "directory", "invalid", "extra"]
)
async def test_rejects_invalid_selection_without_writes(source, tmp_path, kind):
    _, _, archive, _ = source
    path = archive
    body = {}
    if kind == "relative":
        path = "backup.atcb"
    elif kind == "missing":
        path = tmp_path / "missing.atcb"
    elif kind == "symlink":
        path = tmp_path / "link.atcb"
        path.symlink_to(archive)
    elif kind == "directory":
        path = tmp_path
    elif kind == "invalid":
        path = tmp_path / "invalid.atcb"
        path.write_bytes(b"not an archive")
    else:
        body["destination"] = "/never/write"
    before = snapshot(tmp_path)
    with client() as api:
        response = api.post("/api/backup/inspect", json={"path": str(path), **body})
    assert response.status_code == (422 if kind == "extra" else 400), response.text
    assert snapshot(tmp_path) == before
