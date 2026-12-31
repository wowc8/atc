"""Activation preparation exercises actual staged artifacts, never real homes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.unit.test_recovery_wizard import client, plan, stage_payload

pytest_plugins = ["tests.unit.test_portable_restore", "tests.unit.test_recovery_wizard"]


async def staged(source):
    with client() as http:
        prepared = plan(http, source[2]).json()
        response = http.post("/api/backup/recovery/stage", json=stage_payload(source[2], prepared))
        assert response.status_code == 200, response.text
        return response.json()


async def test_consent_persistent_and_no_runtime(source, disposable_home, monkeypatch):
    from atc.backup.activation import PENDING
    from atc.backup.review import review_home

    result = await staged(source)
    destination = Path(result["home"])
    before = {p.name: p.read_bytes() for p in destination.iterdir()}
    with client() as http:
        preview = http.post(
            "/api/backup/recovery/activation/plan",
            json={"operation_id": "11111111-1111-4111-8111-111111111111"},
        )
        assert preview.status_code == 200, preview.text
        document = preview.json()
        response = http.post(
            "/api/backup/recovery/activation/prepare",
            json={
                "operation_id": "11111111-1111-4111-8111-111111111111",
                "document": document,
                "confirmed": True,
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["state"] == "activation_prepared"
        assert response.json()["runtime_enabled"] is False
        assert response.json()["agents_paused"] is True
        assert (
            http.post(
                "/api/backup/recovery/activation/prepare",
                json={
                    "operation_id": "11111111-1111-4111-8111-111111111111",
                    "document": document,
                    "confirmed": True,
                },
            ).status_code
            == 400
        )
    assert {p.name: p.read_bytes() for p in destination.iterdir() if p.name != PENDING} == before
    record = json.loads((destination / PENDING).read_bytes())
    assert record["document"] == document
    monkeypatch.setenv("ATC_HOME", str(destination))
    with pytest.raises(ValueError, match="activation.*pending"):
        review_home()


@pytest.mark.parametrize(
    "fault",
    ["changed_db", "changed_audit", "changed_identity", "busy", "unconfirmed", "stale_consent"],
)
async def test_refuses_without_writes(source, disposable_home, fault):
    from atc.backup.activation import PENDING
    from atc.core.home_ownership import HomeLease

    result = await staged(source)
    destination = Path(result["home"])
    lease = None
    with client() as http:
        document = http.post(
            "/api/backup/recovery/activation/plan",
            json={"operation_id": "11111111-1111-4111-8111-111111111111"},
        ).json()
        if fault.startswith("changed_"):
            name = {
                "changed_db": "atc.db",
                "changed_audit": "mapping-audit.json",
                "changed_identity": ".atc-review.json",
            }[fault]
            with (destination / name).open("ab") as stream:
                stream.write(b"changed")
        elif fault == "busy":
            lease = HomeLease(destination)
        elif fault == "stale_consent":
            document["agents_paused"] = False
        try:
            response = http.post(
                "/api/backup/recovery/activation/prepare",
                json={
                    "operation_id": "11111111-1111-4111-8111-111111111111",
                    "document": document,
                    "confirmed": fault != "unconfirmed",
                },
            )
            assert response.status_code in (400, 422), response.text
            assert not (destination / PENDING).exists()
        finally:
            if lease:
                lease.close()


async def test_interrupted_publication_retains_blocker(source, disposable_home, monkeypatch):
    from atc.backup import activation
    from atc.backup.review import review_home

    result = await staged(source)
    destination = Path(result["home"])
    with client() as http:
        document = http.post(
            "/api/backup/recovery/activation/plan",
            json={"operation_id": "11111111-1111-4111-8111-111111111111"},
        ).json()

        def interrupted(path, data):
            path.write_bytes(b'{"partial":')
            raise OSError("injected publication failure")

        monkeypatch.setattr(activation, "_publish", interrupted)
        response = http.post(
            "/api/backup/recovery/activation/prepare",
            json={
                "operation_id": "11111111-1111-4111-8111-111111111111",
                "document": document,
                "confirmed": True,
            },
        )
        assert response.status_code == 400
    monkeypatch.setenv("ATC_HOME", str(destination))
    with pytest.raises(ValueError, match="activation.*pending"):
        review_home()
    assert (destination / activation.PENDING).read_bytes() == b'{"partial":'


@pytest.mark.parametrize("kind", ["partial", "directory", "symlink", "io"])
@pytest.mark.parametrize("starter", ["public", "internal", "review", "private_review"])
def test_pending_guard_matrix(tmp_path, monkeypatch, kind, starter):
    from atc.api.app import _create_app, create_app
    from atc.backup.activation import PENDING
    from atc.backup.review import _create_review_app, create_review_app

    monkeypatch.setenv("ATC_HOME", str(tmp_path))
    pending = tmp_path / PENDING
    if kind == "partial":
        pending.write_bytes(b"{")
    elif kind == "directory":
        pending.mkdir()
    elif kind == "symlink":
        pending.symlink_to(tmp_path / "absent")
    else:
        original = Path.lstat

        def uncertain(path, *args, **kwargs):
            if path == pending:
                raise OSError("injected uncertain pending lookup")
            return original(path, *args, **kwargs)

        monkeypatch.setattr(Path, "lstat", uncertain)
    starters = {
        "public": create_app,
        "internal": _create_app,
        "review": lambda: create_review_app(tmp_path),
        "private_review": lambda: _create_review_app(tmp_path),
    }
    with pytest.raises(ValueError, match="activation.*pending"):
        starters[starter]()
    # Failed construction must release the destination lease.
    from atc.core.home_ownership import HomeLease

    HomeLease(tmp_path).close()


async def test_simultaneous_prepare_has_one_owner(source, disposable_home):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from atc.backup.activation import PENDING, activation_plan, prepare_activation
    from atc.core.home_ownership import HomeLease

    destination = Path((await staged(source))["home"])
    document = activation_plan(destination)
    before = {p.name: p.read_bytes() for p in destination.iterdir()}
    barrier = Barrier(2)

    def prepare():
        barrier.wait(timeout=5)
        try:
            return prepare_activation(destination, document)
        except BlockingIOError:
            return None
        except ValueError as exc:
            assert "activation transition pending" in str(exc)
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: prepare(), range(2)))
    winners = [result for result in results if result is not None]
    assert len(winners) == 1
    assert (
        json.loads((destination / PENDING).read_bytes())["transaction_id"]
        == winners[0]["transaction_id"]
    )
    assert {p.name: p.read_bytes() for p in destination.iterdir() if p.name != PENDING} == before
    HomeLease(destination).close()


@pytest.mark.parametrize("boundary", ["file", "directory"])
async def test_real_publish_sync_failure_retains_guard(
    source, disposable_home, monkeypatch, boundary
):
    import os
    import stat

    from atc.backup.activation import PENDING, activation_plan, prepare_activation
    from atc.backup.review import guard_incomplete
    from atc.core.home_ownership import HomeLease

    destination = Path((await staged(source))["home"])
    document = activation_plan(destination)
    original = os.fsync
    injected = []

    def fail_sync(fd):
        is_directory = stat.S_ISDIR(os.fstat(fd).st_mode)
        if is_directory == (boundary == "directory"):
            injected.append(boundary)
            raise OSError("injected real fsync failure")
        return original(fd)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", fail_sync)
        with pytest.raises(OSError, match="real fsync"):
            prepare_activation(destination, document)
    assert injected == [boundary]
    record = (destination / PENDING).read_bytes()
    assert json.loads(record)["document"] == document
    with pytest.raises(ValueError, match="activation.*pending"):
        guard_incomplete(destination)
    with pytest.raises(ValueError, match="activation.*pending"):
        prepare_activation(destination, document)
    assert (destination / PENDING).read_bytes() == record
    HomeLease(destination).close()


async def test_review_rechecks_pending_after_lease_acquisition(
    source, disposable_home, monkeypatch
):
    from atc.backup.activation import PENDING
    from atc.backup.review import create_review_app, review_home
    from atc.core import home_ownership

    destination = Path((await staged(source))["home"])
    monkeypatch.setenv("ATC_HOME", str(destination))
    assert review_home() == destination
    original = home_ownership.HomeLease

    def raced_lease(home):
        lease = original(home)
        (destination / PENDING).write_bytes(b"{")
        return lease

    with monkeypatch.context() as patch:
        patch.setattr(home_ownership, "HomeLease", raced_lease)
        with pytest.raises(ValueError, match="activation.*pending"):
            create_review_app(destination)
    original(destination).close()


async def test_review_cannot_open_during_prepare_publication(source, disposable_home, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from atc.backup import activation
    from atc.backup.review import create_review_app

    destination = Path((await staged(source))["home"])
    document = activation.activation_plan(destination)
    entered, release = Event(), Event()
    publish = activation._publish

    def held_publish(path, data):
        entered.set()
        assert release.wait(timeout=5)
        publish(path, data)

    monkeypatch.setattr(activation, "_publish", held_publish)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(activation.prepare_activation, destination, document)
        try:
            assert entered.wait(timeout=5)
            with pytest.raises(BlockingIOError):
                create_review_app(destination)
        finally:
            release.set()
        assert future.result(timeout=5)["state"] == "activation_prepared"
    with pytest.raises(ValueError, match="activation.*pending"):
        create_review_app(destination)
