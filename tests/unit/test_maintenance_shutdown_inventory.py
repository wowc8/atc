"""Synthetic empty-only shutdown inventory; no server or provider launches."""

import asyncio
import json
import socket
from types import SimpleNamespace

import aiosqlite
import pytest

from atc.core.maintenance import Admission, MaintenanceRefused
from atc.core.maintenance_shutdown import prepare


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "inventory",
    ["empty", "session", "parented_helper", "orphan", "missing_sessions", "missing_helpers"],
)
@pytest.mark.parametrize("label", ["running", "completed", "failed", "cancelled"])
async def test_complete_empty_inventory_required_before_handoff(tmp_path, inventory, label):
    # Real SQLite snapshot and real duplicated socket, synthetic lease only.
    # No status label or absent external identity is closure evidence.
    private = tmp_path / ".atc"
    private.mkdir()
    checkpoint = private / "database-checkpoint-backend-generation.sqlite3"
    intent = private / "maintenance-intent.json"
    checkpoint.write_bytes(b"retained checkpoint")
    intent.write_bytes(b"retained blocker")
    snapshots = {path: path.read_bytes() for path in (checkpoint, intent)}
    with (tmp_path / "lease").open("wb") as lease_file, socket.socket() as transport:
        async with aiosqlite.connect(":memory:") as db:
            if inventory != "missing_sessions":
                await db.execute(
                    "CREATE TABLE sessions(status,id PRIMARY KEY,provider,host,tmux_pane)"
                )
            if inventory != "missing_helpers":
                await db.execute(
                    "CREATE TABLE provider_helper_runs"
                    "(id,provider,helper_id,parent_session_id REFERENCES sessions(id) "
                    "ON DELETE CASCADE,status)"
                )
            # Only the abnormal orphan fixture disables FK enforcement. This is
            # a reduced schema, not production migrations/required-column proof.
            if inventory != "orphan":
                await db.execute("PRAGMA foreign_keys=ON")
            if inventory in {"session", "parented_helper"}:
                await db.execute(
                    "INSERT INTO sessions VALUES (?, 's', 'unsupported', NULL, NULL)", (label,)
                )
            if inventory in {"parented_helper", "orphan"}:
                await db.execute(
                    "INSERT INTO provider_helper_runs VALUES ('h','unsupported',NULL,?,?)",
                    ("missing-parent" if inventory == "orphan" else "s", label),
                )
                violations = await (await db.execute("PRAGMA foreign_key_check")).fetchall()
                assert bool(violations) == (inventory == "orphan")

            # Deliberately simulate even an optimistic idle drain. The independent
            # shutdown inventory must refuse before it creates the handoff.
            class IdleGate(Admission):
                async def drain(self, db):
                    assert self.fenced and self.inflight == 0
                    return {"work": "idle"}

            gate = IdleGate("instance", "backend-generation")
            gate.fence(gate.instance_id, gate.generation)
            state = SimpleNamespace(
                maintenance_shutdown=lambda: pytest.fail("prepare must not start shutdown"),
                home_lease=SimpleNamespace(
                    fd=lease_file.fileno(), home=tmp_path, generation=gate.generation
                ),
                db=db,
            )
            app = SimpleNamespace(state=state)
            try:
                if inventory == "empty":
                    result = await prepare(app, gate, transport)
                    assert result["shutdown_requested"] is True
                    assert result["canonical_home"] == str(tmp_path)
                    assert state.maintenance_handoff.fileno() != transport.fileno()
                else:
                    reason = (
                        "retained_runtime_inventory_unavailable"
                        if inventory.startswith("missing_")
                        else "retained_runtime_shutdown_unavailable"
                    )
                    with pytest.raises(MaintenanceRefused, match=reason):
                        await prepare(app, gate, transport)
                    assert not hasattr(state, "maintenance_handoff")
                assert gate.fenced
                assert {path: path.read_bytes() for path in snapshots} == snapshots
                assert sorted(path.name for path in private.iterdir()) == sorted(
                    path.name for path in snapshots
                )
            finally:
                handoff = getattr(state, "maintenance_handoff", None)
                if handoff is not None:
                    handoff.close()


@pytest.mark.asyncio
async def test_helper_only_owned_shutdown_closes_channel_without_handoff(tmp_path, monkeypatch):
    """Both native Quit and maintenance send this same owned shutdown frame.

    No native/backend process is launched. The separate Rust test covers native
    retention after this silent channel refusal; this test exercises real prepare.
    """
    from atc.core.owned_transport import serve

    private = tmp_path / ".atc"
    private.mkdir(mode=0o700)
    intent = private / "maintenance-intent.json"
    checkpoint = private / "database-checkpoint-generation.sqlite3"
    intent.write_bytes(b"retained intent")
    checkpoint.write_bytes(b"retained checkpoint")
    snapshots = {path: path.read_bytes() for path in (intent, checkpoint)}
    gate = Admission("instance", "generation")
    gate.fence(gate.instance_id, gate.generation)
    reader = asyncio.StreamReader()
    reader.feed_data(
        json.dumps(
            dict(
                protocol_version=1,
                owner=7,
                operation="shutdown",
                identity=[gate.instance_id, gate.generation],
            )
        ).encode()
        + b"\n"
    )
    reader.feed_eof()

    class Writer:
        closed = False

        def get_extra_info(self, name):
            assert name == "socket"
            return None  # Any attempted handoff duplication would fail.

        def write(self, data):
            pytest.fail("refused shutdown must not acknowledge success")

        def close(self):
            self.closed = True

        async def wait_closed(self):
            pass

    writer = Writer()

    async def connect(*args, **kwargs):
        return reader, writer

    monkeypatch.setattr(asyncio, "open_unix_connection", connect)
    with (tmp_path / "lease").open("wb") as lease_file:
        async with aiosqlite.connect(":memory:") as db:
            await db.execute("CREATE TABLE sessions(status,id,provider,host,tmux_pane)")
            await db.execute("CREATE TABLE provider_helper_runs(id,parent_session_id,status)")
            await db.execute("INSERT INTO provider_helper_runs VALUES ('h','missing','completed')")
            db.row_factory = aiosqlite.Row
            assert (await gate.drain(db))["work"] == "idle"
            state = SimpleNamespace(
                db=db,
                home_lease=SimpleNamespace(
                    fd=lease_file.fileno(), home=tmp_path, generation=gate.generation
                ),
                maintenance_shutdown=lambda: pytest.fail("must not start finalizers"),
            )
            await serve(str(private / "ipc"), 7, gate, SimpleNamespace(state=state))
            assert writer.closed
            assert gate.fenced
            assert not hasattr(state, "maintenance_handoff")
            assert {path: path.read_bytes() for path in snapshots} == snapshots
            assert sorted(path.name for path in private.iterdir()) == sorted(
                path.name for path in snapshots
            )
            with (
                pytest.raises(MaintenanceRefused, match="maintenance_admission_fenced"),
                gate.enter(),
            ):
                pytest.fail("refusal must retain the admission fence")
