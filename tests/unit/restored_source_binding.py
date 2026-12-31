"""Supported retained source binding for disposable private runtime tests."""

import hashlib
import json
from contextlib import contextmanager

from atc.core.home_ownership import HomeLease


@contextmanager
def trusted_source(monkeypatch, native, receipt):
    native.mkdir(mode=0o700)
    source_lease = HomeLease(native)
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
    phase = "checkpointed_before_mutation"
    files = {
        "maintenance-intent.json": intent,
        "restored-source-transaction.json": binding,
        "restored-source-checkpoint.json": checkpoint,
        "native-checkpoint/complete.json": {"entries": entries},
        "transaction-state.json": {"phase": phase},
    }
    for name, value in files.items():
        (metadata / name).write_text(json.dumps(value))
    monkeypatch.setenv("ATC_RESTORED_SOURCE_HOME", str(native))
    monkeypatch.setenv("ATC_RESTORED_SOURCE_LEASE", str(source_lease.fd))
    for variable, name in (
        ("CHECKPOINT", "restored-source-checkpoint.json"),
        ("MANIFEST", "native-checkpoint/complete.json"),
    ):
        monkeypatch.setenv(
            "ATC_RESTORED_SOURCE_" + variable,
            hashlib.sha256((metadata / name).read_bytes()).hexdigest(),
        )
    try:
        yield native
    finally:
        source_lease.close()
