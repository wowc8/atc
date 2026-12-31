"""Restricted replacement admission; ordinary intent refusal remains unconditional."""

import json
import os
from contextlib import suppress
from unittest.mock import Mock

import pytest

from atc.api import app as module
from atc.backup.review import review_home
from atc.core.home_ownership import HomeLease


@pytest.fixture
def replacement(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ATC_HOME", str(tmp_path))
    owner = HomeLease(tmp_path)
    marker = tmp_path / ".atc/maintenance-intent.json"
    marker.parent.mkdir()
    marker.write_text(json.dumps({"purpose": "signed_update", "candidate_generation": 2}))
    fd = os.dup(owner.fd)
    monkeypatch.setenv("ATC_REPLACEMENT_LEASE", str(fd))
    monkeypatch.setenv("ATC_REPLACEMENT_GENERATION", "2")
    yield tmp_path, marker, fd
    with suppress(OSError):
        if os.fstat(fd).st_ino == os.fstat(owner.fd).st_ino:
            os.close(fd)
    owner.close()


def test_ordinary_review_never_uses_replacement_environment(replacement):
    with pytest.raises(ValueError, match="maintenance_recovery_required"):
        review_home()


@pytest.mark.parametrize("distinct_native", [False, True])
def test_authenticated_factory_reaches_settings_fenced(replacement, monkeypatch, distinct_native):
    from atc.config import Settings

    home, marker, _ = replacement
    if distinct_native:
        native = home / "native"
        native.mkdir()
        monkeypatch.setenv("HOME", str(native))
    before = marker.read_bytes()
    monkeypatch.setattr(module, "load_settings", Mock(return_value=Settings()))
    monkeypatch.setattr(module, "init_sentry", Mock())
    app = module.create_app()
    try:
        assert app.state.home_lease.home == home.resolve()
        assert app.state.maintenance.fenced
        assert app.state.replacement_pending
        assert marker.read_bytes() == before
    finally:
        app.state.home_lease.close()


@pytest.mark.parametrize(
    "fault", ["stale", "wrong_fd", "unrelated_home", "review", "cleanup", "symlink", "boolean"]
)
def test_invalid_replacement_refused_before_settings(replacement, monkeypatch, fault):
    home, marker, _ = replacement
    if fault == "stale":
        monkeypatch.setenv("ATC_REPLACEMENT_GENERATION", "3")
    elif fault == "wrong_fd":
        monkeypatch.setenv("ATC_REPLACEMENT_LEASE", "999999")
    elif fault == "unrelated_home":
        other = home / "other"
        other.mkdir()
        monkeypatch.setenv("HOME", str(other))
        (other / ".atc").mkdir()
        (other / ".atc/maintenance-intent.json").write_text("unrelated")
    elif fault == "review":
        (home / ".atc-review.json").write_text("{}")
    elif fault == "symlink":
        target = home / "intent-copy"
        marker.rename(target)
        marker.symlink_to(target)
    elif fault == "boolean":
        marker.write_text('{"purpose":"signed_update","candidate_generation":true}')
        monkeypatch.setenv("ATC_REPLACEMENT_GENERATION", "1")
    else:
        (home / ".atc/maintenance-intent.cleanup-pending").write_text("blocked")
    settings = Mock(side_effect=AssertionError("settings must not load"))
    monkeypatch.setattr(module, "load_settings", settings)
    with pytest.raises((ValueError, OSError)):
        module.create_app()
    settings.assert_not_called()
    assert marker.exists()


@pytest.mark.parametrize("name", ["maintenance-intent.json", "maintenance-intent.cleanup-pending"])
@pytest.mark.parametrize("entry", ["empty", "corrupt", "directory", "dangling", "io"])
def test_distinct_native_blocker_refuses_authenticated_replacement(
    replacement, monkeypatch, name, entry
):
    from pathlib import Path

    home, own_marker, _ = replacement
    native = home / "native"
    native.mkdir()
    monkeypatch.setenv("HOME", str(native))
    marker = native / ".atc" / name
    marker.parent.mkdir()
    if entry == "directory":
        marker.mkdir()
    elif entry == "dangling":
        marker.symlink_to(marker.parent / "absent")
    elif entry == "io":
        original = Path.lstat

        def denied(path):
            if path == marker:
                raise PermissionError("synthetic denial")
            return original(path)

        monkeypatch.setattr(Path, "lstat", denied)
    else:
        marker.write_bytes(b"{" if entry == "corrupt" else b"")
    before = own_marker.read_bytes()
    settings = Mock(side_effect=AssertionError("settings must not load"))
    monkeypatch.setattr(module, "load_settings", settings)
    with pytest.raises(ValueError, match="maintenance_recovery_required"):
        module.create_app()
    settings.assert_not_called()
    assert own_marker.read_bytes() == before
    assert not (home / "atc.db").exists()
    if entry != "io":
        assert marker.lstat()


@pytest.mark.parametrize("fault", [None, "candidate", "phase", "source", "boolean"])
def test_restore_rollback_admission_is_fresh_and_phase_bound(replacement, monkeypatch, fault):
    from atc.config import Settings

    home, marker, _ = replacement
    record = {
        "purpose": "restore_activation",
        "current_generation": 1,
        "candidate_generation": 2,
        "rollback_generation": 3,
    }
    marker.write_text(json.dumps(record))
    state = {"phase": "restore_source_restart_pending_3"}
    if fault == "candidate":
        monkeypatch.setenv("ATC_REPLACEMENT_GENERATION", "2")
    else:
        monkeypatch.setenv("ATC_REPLACEMENT_GENERATION", "3")
    if fault == "phase":
        state["phase"] = "restore_aborted_source_preserved"
    if fault == "source":
        record["current_generation"] = 9
    if fault == "boolean":
        record["rollback_generation"] = True
    marker.write_text(json.dumps(record))
    (home / ".atc/transaction-state.json").write_text(json.dumps(state))
    settings = Mock(return_value=Settings())
    monkeypatch.setattr(module, "load_settings", settings)
    monkeypatch.setattr(module, "init_sentry", Mock())
    if fault is not None:
        with pytest.raises(ValueError, match="replacement_intent_mismatch"):
            module.create_app()
        settings.assert_not_called()
    else:
        app = module.create_app()
        try:
            assert app.state.maintenance.fenced
            assert app.state.replacement_pending
            assert app.state.home_lease.native_generation == 3
            assert marker.exists()
        finally:
            app.state.home_lease.close()


def test_unlocked_canonical_fd_is_not_inherited(tmp_path):
    owner = HomeLease(tmp_path)
    fd = os.dup(owner.fd)
    import fcntl

    fcntl.flock(owner.fd, fcntl.LOCK_UN)
    try:
        with pytest.raises(ValueError, match="replacement_lease_not_retained"):
            HomeLease.inherited_replacement(tmp_path, fd, 2)
    finally:
        os.close(fd)
        owner.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault", [None, "phase", "identity", "transaction", "candidate", "resume", "receipt", "boolean"]
)
async def test_source_rollback_private_commit_unfences_only_exact_binding(tmp_path, fault):
    import asyncio
    import tempfile
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from atc.core.maintenance import Admission
    from atc.core.owned_transport import serve

    gate = Admission("instance", "fresh-runtime")
    gate.fenced = True
    gate.drain = AsyncMock(return_value={"work": "idle"})
    app = SimpleNamespace(
        state=SimpleNamespace(
            home_lease=SimpleNamespace(home=tmp_path, ready=True),
            replacement_pending=True,
        )
    )
    metadata = tmp_path / ".atc"
    metadata.mkdir()
    intent = {
        "purpose": "restore_activation",
        "current_generation": 1,
        "candidate_generation": 2,
        "rollback_generation": 3,
    }
    checkpoint = {
        "operation_id": "operation",
        "transaction_id": "transaction",
        "destination": {"home": "retained"},
        "source_generation": 1,
        "state": "source_checkpointed",
    }
    receipt = dict(
        checkpoint,
        state="source_rollback_committed",
        native_generation=3,
        identity=[gate.instance_id, gate.generation],
        agents_paused=True,
        auto_resume=False,
    )
    phase = {"phase": "restore_source_handoff_committed_3"}
    if fault == "phase":
        phase["phase"] = "restore_source_ready_paused_3"
    if fault == "identity":
        receipt["identity"] = [gate.instance_id, "stale"]
    if fault == "transaction":
        receipt["transaction_id"] = "other"
    if fault == "candidate":
        intent["rollback_generation"] = 2
    if fault == "resume":
        receipt["auto_resume"] = True
    if fault == "boolean":
        intent["current_generation"] = True
    for name, record in [
        ("maintenance-intent.json", intent),
        ("transaction-state.json", phase),
        ("restored-source-checkpoint.json", checkpoint),
    ]:
        (metadata / name).write_text(json.dumps(record))
    if fault != "receipt":
        (metadata / "restored-source-rollback-commit.json").write_text(json.dumps(receipt))
    with tempfile.TemporaryDirectory(prefix="atc-rollback-", dir="/tmp") as directory:
        socket = str(Path(directory) / "owner.sock")
        connections = asyncio.Queue()
        server = await asyncio.start_unix_server(
            lambda r, w: connections.put_nowait((r, w)), socket
        )
        async with server:
            task = asyncio.create_task(serve(socket, 3, gate, app))
            reader, writer = await asyncio.wait_for(connections.get(), 2)
            try:
                writer.write(
                    json.dumps(
                        {
                            "protocol_version": 1,
                            "owner": 3,
                            "operation": "replacement_activate",
                            "identity": [gate.instance_id, gate.generation],
                        }
                    ).encode()
                    + b"\n"
                )
                await writer.drain()
                reply = await asyncio.wait_for(reader.readline(), 2)
                if fault is None:
                    assert json.loads(reply) == {"activated": True}
                    assert not gate.fenced
                    assert not app.state.replacement_pending
                else:
                    assert reply == b""
                    assert gate.fenced
                    assert app.state.replacement_pending
                assert (metadata / "maintenance-intent.json").is_file()
            finally:
                writer.close()
                await writer.wait_closed()
                await asyncio.wait_for(task, 2)
