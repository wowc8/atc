"""Real engine integration; synthetic archives and disposable HOME only."""

from __future__ import annotations

import copy
import fcntl
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.unit.test_portable_restore import snapshot

pytest_plugins = ["tests.unit.test_portable_restore"]
OP = "11111111-1111-4111-8111-111111111111"


def client():
    from atc.api.routers.backup import router

    app = FastAPI()
    app.include_router(router, prefix="/api/backup")
    return TestClient(app)


@pytest.fixture
def disposable_home(tmp_path, monkeypatch):
    # Plugin registration is global: only explicit consumers may change HOME.
    home = tmp_path / "os-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("ATC_HOME", str(home))
    return home


def plan(http, archive, projects=None, roots=None):
    inventory = http.post("/api/backup/inspect", json={"path": str(archive)})
    assert inventory.status_code == 200, inventory.text
    return http.post(
        "/api/backup/recovery/plan",
        json={
            "path": str(archive),
            "archive_sha256": inventory.json()["archive_sha256"],
            "operation_id": OP,
            "projects": {"p": None} if projects is None else projects,
            "roots": [] if roots is None else roots,
            "root_mappings": [],
        },
    )


def stage_payload(archive, prepared):
    return {
        "path": str(archive),
        "operation_id": OP,
        "confirmed": True,
        "destination": prepared["destination"],
        "document": prepared["document"],
    }


async def test_settings_inventory_plan_stage_restart(source, disposable_home, monkeypatch):
    home, _, archive, _ = source
    before = snapshot(home)
    forbidden = Mock(side_effect=AssertionError("runtime/config entered"))
    for target in (
        "atc.api.app.load_settings",
        "atc.api.app.run_migrations",
        "atc.api.app.init_sentry",
        "subprocess.Popen",
        "atc.providers.registry.create_provider_runtime",
    ):
        monkeypatch.setattr(target, forbidden)
    with client() as http:
        response = plan(http, archive, {"p": "/local/repo"}, ["/local"])
        assert response.status_code == 200, response.text
        prepared = response.json()
        assert not (disposable_home / ".atc-restore-homes").exists()
        payload = stage_payload(archive, prepared)
        changed = copy.deepcopy(payload)
        changed["document"]["approval"]["approval_sha256"] = "wrong"
        assert http.post("/api/backup/recovery/stage", json=changed).status_code == 400
        result = http.post("/api/backup/recovery/stage", json=payload)
        assert result.status_code == 200, result.text
        restored = result.json()
        assert restored["state"] == "paused_review"
        assert restored["activation_allowed"] is False
        assert restored["project_count"] == 1
        destination = Path(restored["home"])
        assert destination.parent == disposable_home / ".atc-restore-homes"
        staged = snapshot(destination)
        assert restored["identity"]["mode"] == "review"
        duplicate = http.post("/api/backup/recovery/stage", json=payload)
        assert duplicate.status_code == 400
        assert snapshot(destination) == staged
        monkeypatch.setenv("ATC_HOME", str(destination))
        from atc.api.app import create_app

        for _ in range(2):
            with TestClient(create_app()) as review:
                assert review.get("/api/review").json()["activation_allowed"] is False
                assert review.post("/api/tower/start").status_code == 403
        assert snapshot(destination) == staged
        assert http.post("/api/backup/restore", json={"path": str(archive)}).status_code == 409
    assert snapshot(home) == before
    forbidden.assert_not_called()


@pytest.mark.parametrize(
    "projects,roots",
    [
        ({}, []),
        ({"unknown": None}, []),
        ({"p": "/outside/repo"}, ["/local"]),
        ({"p": "/local/repo"}, []),
    ],
)
async def test_invalid_decisions_no_publication(source, disposable_home, projects, roots):
    with client() as http:
        assert plan(http, source[2], projects, roots).status_code == 400
    assert snapshot(disposable_home) == {}


@pytest.mark.parametrize("state", ["symlink", "public", "locked", "archive_changed", "existing"])
async def test_publication_ownership_and_archive_binding(source, disposable_home, state):
    home, _, archive, _ = source
    with client() as http:
        prepared = plan(http, archive).json()
        parent = disposable_home / ".atc-restore-homes"
        if state == "symlink":
            parent.symlink_to(home, target_is_directory=True)
        else:
            parent.mkdir(mode=0o700)
        lock = None
        if state == "public":
            parent.chmod(0o755)
        elif state == "locked":
            lock = (parent / ".owner.lock").open("wb")
            (parent / ".owner.lock").chmod(0o600)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        elif state == "archive_changed":
            archive.write_bytes(archive.read_bytes() + b"changed")
        elif state == "existing":
            Path(prepared["destination"]).mkdir()
            (Path(prepared["destination"]) / "sentinel").write_text("keep")
        before = snapshot(home)
        try:
            response = http.post(
                "/api/backup/recovery/stage", json=stage_payload(archive, prepared)
            )
            assert response.status_code == 400, response.text
        finally:
            if lock is not None:
                lock.close()
        assert snapshot(home) == before
        if state == "existing":
            assert snapshot(Path(prepared["destination"])) == {"sentinel": b"keep"}
        else:
            assert not Path(prepared["destination"]).exists()


@pytest.mark.parametrize(
    "change,status",
    [
        ({"destination": "/active"}, 400),
        ({"confirmed": False}, 422),
        ({"operation_id": "../existing"}, 422),
        ({"target": "/active"}, 422),
    ],
)
async def test_confirmation_and_destination_bound_before_writes(
    source, disposable_home, change, status
):
    with client() as http:
        prepared = plan(http, source[2]).json()
        payload = {**stage_payload(source[2], prepared), **change}
        assert http.post("/api/backup/recovery/stage", json=payload).status_code == status
    assert snapshot(disposable_home) == {}


async def test_destination_change_and_active_home_rejected(source, disposable_home, monkeypatch):
    with client() as http:
        prepared = plan(http, source[2]).json()
        destination = Path(prepared["destination"])
        destination.mkdir(parents=True)
        monkeypatch.setenv("ATC_HOME", str(destination))
        assert (
            http.post(
                "/api/backup/recovery/stage", json=stage_payload(source[2], prepared)
            ).status_code
            == 400
        )
        assert snapshot(destination) == {}


@pytest.mark.parametrize("path", ["relative.atcb", "/missing.atcb"])
def test_invalid_archive_paths(path):
    with client() as http:
        assert http.post("/api/backup/inspect", json={"path": path}).status_code == 400
