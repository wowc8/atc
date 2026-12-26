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
