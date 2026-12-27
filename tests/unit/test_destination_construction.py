"""Dual-root authority is exact, retained, and construction-only."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from tests.unit.test_restored_generation import prepared

pytest_plugins = ["tests.unit.test_portable_restore", "tests.unit.test_recovery_wizard"]


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "transaction",
        "checkpoint",
        "manifest",
        "generation",
        "bool_generation",
        "wrong_root",
        "cleanup",
        "lease",
        "phase",
    ],
)
async def test_exact_dual_root_factory(source, disposable_home, monkeypatch, tmp_path, fault):
    from atc.backup.restored_generation import materialize_generation
    from atc.backup.restored_runtime import authorized, create_app
    from atc.backup.review import guard_maintenance_intent, review_home
    from atc.core.home_ownership import HomeLease

    staged, prepared_record = await prepared(source)
    receipt = materialize_generation(staged, prepared_record["transaction_id"])
    candidate = Path(receipt["home"])
    native = tmp_path / "live-source"
    native.mkdir()
    source_lease = HomeLease(native)
    destination_lease = HomeLease(candidate)
    metadata = native / ".atc"
    metadata.mkdir()
    checkpoint_dir = metadata / "native-checkpoint"
    checkpoint_dir.mkdir()
    entries = []
    for name in ("payload", "config", "database"):
        (checkpoint_dir / name).write_bytes(b"checkpoint")
        entries.append(
            {
                "name": name,
                "bytes": 10,
                "mode": 420,
                "sha256": hashlib.sha256(b"checkpoint").hexdigest(),
            }
        )
    intent = {
        "purpose": "restore_activation",
        "current_generation": 1,
        "candidate_generation": 2,
        "rollback_generation": 3,
    }
    binding = {
        "version": 1,
        "state": "source_stop_pending",
        "operation_id": "operation",
        "transaction_id": receipt["transaction_id"],
        "source_home": str(native),
        "source_journal": str(metadata / "maintenance-intent.json"),
        "source_generation": 1,
        "candidate_generation": 2,
        "rollback_generation": 3,
        "destination": receipt,
        "runtime_enabled": False,
        "auto_resume": False,
    }
    checkpoint = {**binding, "state": "source_checkpointed", "agents_paused": True}
    if fault == "transaction":
        binding["transaction_id"] = "wrong"
    if fault == "bool_generation":
        intent["current_generation"] = True
    phase = "rollback_restoring" if fault == "phase" else "checkpointed_before_mutation"
    files = {
        "maintenance-intent.json": intent,
        "restored-source-transaction.json": binding,
        "restored-source-checkpoint.json": checkpoint,
        "native-checkpoint/complete.json": {"entries": entries},
        "transaction-state.json": {"phase": phase},
    }
    for name, value in files.items():
        (metadata / name).write_text(json.dumps(value))
    before = {name: (metadata / name).read_bytes() for name in files}
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: native))
    monkeypatch.setenv("ATC_HOME", str(candidate))
    inherited = os.dup(destination_lease.fd)
    monkeypatch.setenv("ATC_REPLACEMENT_LEASE", str(inherited))
    monkeypatch.setenv("ATC_REPLACEMENT_GENERATION", "3" if fault == "generation" else "2")
    monkeypatch.setenv("ATC_RESTORED_TRANSACTION", receipt["transaction_id"])
    monkeypatch.setenv(
        "ATC_RESTORED_SOURCE_HOME", str(candidate if fault == "wrong_root" else native)
    )
    monkeypatch.setenv(
        "ATC_RESTORED_SOURCE_LEASE",
        str(destination_lease.fd if fault == "lease" else source_lease.fd),
    )
    for variable, name in (
        ("CHECKPOINT", "restored-source-checkpoint.json"),
        ("MANIFEST", "native-checkpoint/complete.json"),
    ):
        digest = hashlib.sha256(before[name]).hexdigest()
        if fault == variable.lower():
            digest = "bad"
        monkeypatch.setenv("ATC_RESTORED_SOURCE_" + variable, digest)
    if fault == "cleanup":
        (metadata / "maintenance-intent.cleanup-pending").write_text("retain")
    app = None
    try:
        if fault:
            with pytest.raises((ValueError, OSError)):
                create_app()
        else:
            app = create_app()
            assert app.state.maintenance.fenced
            assert app.state.replacement_pending
            assert app.state.home_lease.instance_id == receipt["identity"]["instance_id"]
            assert app.state.home_lease.generation == receipt["identity"]["generation"]
        assert not authorized(candidate)
        with pytest.raises(ValueError):
            review_home()
        with pytest.raises(ValueError):
            guard_maintenance_intent(candidate)
        assert {name: (metadata / name).read_bytes() for name in files} == before
        assert (candidate / ".atc-staging-incomplete.json").exists()
    finally:
        if app is not None:
            app.state.home_lease.close()
        else:
            os.close(inherited)
        destination_lease.close()
        source_lease.close()


def test_capability_rejects_stale_bytes_and_lost_lease(tmp_path):
    from atc.backup.destination_construction import SourceConstruction
    from atc.core.home_ownership import HomeLease

    source = tmp_path / "source"
    destination = tmp_path / "destination"
    source.mkdir()
    destination.mkdir()
    lease = HomeLease(source)
    (source / "binding").write_bytes(b"exact")
    capability = SourceConstruction(source, lease.fd, destination, (("binding", b"exact"),))
    try:
        capability.revalidate()
        (source / "binding").write_bytes(b"stale")
        with pytest.raises(ValueError, match="stale"):
            capability.revalidate()
        lease.close()
        with pytest.raises(OSError):
            capability.revalidate()
    finally:
        lease.close()
