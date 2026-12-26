"""Disposable evidence and real owned-channel lifecycle regressions."""

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import replace
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock

import aiosqlite
import pytest
from fastapi import FastAPI

from atc.core import maintenance
from atc.core.maintenance import Admission
from atc.core.maintenance_lifecycle import install
from atc.runtime.quiescence import QuiescenceEvidence, QuiescenceState, RetainedRuntime

ROW = ("idle", "s", "test", None, "%1")


def database(rows=None):
    cursor = AsyncMock()
    cursor.fetchall.return_value = [ROW] if rows is None else rows
    return SimpleNamespace(execute=AsyncMock(return_value=cursor)), cursor


def evidence(identity, request, state=QuiescenceState.QUIESCENT):
    return QuiescenceEvidence(
        identity, state, request, asyncio.get_running_loop().time(), request.deadline
    )


def admission(check):
    gate = Admission("i", "g", quiescence_check=check)
    gate.fence("i", "g")
    return gate


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,value",
    [
        (0, None),
        (0, b"s"),
        (0, ""),
        (1, None),
        (1, 1),
        (1, " "),
        (2, 1),
        (2, b"host"),
        (2, ""),
        (3, 1),
        (3, b"%1"),
        (3, ""),
    ],
)
async def test_malformed_identity_never_reaches_provider(field, value):
    fields = list(ROW)
    fields[field + 1] = value
    check = AsyncMock()
    db, cursor = database([tuple(fields)])
    assert (await admission(check).drain(db))["work"] == "unknown"
    check.assert_not_awaited()
    cursor.close.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [
        "session_id",
        "provider",
        "host",
        "pane",
        "string-state",
        "expired",
        "old",
        "generation",
        "malformed",
        "exception",
    ],
)
async def test_invalid_evidence(failure):
    async def check(identity, request):
        result = evidence(identity, request)
        if failure in {"session_id", "provider", "host", "pane"}:
            return replace(result, identity=replace(identity, **{failure: "other"}))
        if failure == "string-state":
            return replace(result, state="quiescent")
        if failure == "expired":
            return replace(result, expires_at=request.started_at)
        if failure == "old":
            return replace(result, observed_at=request.started_at - 1)
        if failure == "generation":
            return replace(result, request=replace(request, generation="other"))
        if failure == "exception":
            raise RuntimeError("unavailable")
        return True

    db, _ = database()
    assert (await admission(check).drain(db))["work"] == "unknown"


@pytest.mark.asyncio
async def test_cached_evidence_rejected_on_repeat_and_new_generation():
    cached = None

    async def check(identity, request):
        nonlocal cached
        if cached is None:
            cached = evidence(identity, request)
        return cached

    db, _ = database()
    gate = admission(check)
    assert (await gate.drain(db))["work"] == "idle"
    assert (await gate.drain(db))["work"] == "unknown"
    other = Admission("i", "new", quiescence_check=check)
    other.fence("i", "new")
    assert (await other.drain(db))["work"] == "unknown"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "stage", ["execute", "fetchall", "close", "provider", "cancel-fetch", "cancel-provider"]
)
async def test_deadline_and_cancellation_finalize(stage):
    started, finalized = asyncio.Event(), asyncio.Event()

    async def stall(*args):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            finalized.set()

    db, cursor = database()
    check = AsyncMock(side_effect=evidence)
    if stage == "execute":
        db.execute.side_effect = stall
    elif stage in {"fetchall", "cancel-fetch"}:
        cursor.fetchall.side_effect = stall
    elif stage == "close":
        cursor.close.side_effect = stall
    else:
        check.side_effect = stall
    task = asyncio.create_task(admission(check).drain(db))
    await asyncio.wait_for(started.wait(), 1)
    if stage.startswith("cancel"):
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        assert (await asyncio.wait_for(task, 0.6))["work"] == "unknown"
    assert finalized.is_set()
    if stage != "execute":
        cursor.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_overflow_active_precedence_and_single_capped_query():
    check = AsyncMock(side_effect=evidence)
    for rows, expected in [
        ([ROW] * 257, "unknown"),
        ([("working", *ROW[1:])] + [ROW] * 256, "active"),
    ]:
        db, cursor = database(rows)
        assert (await admission(check).drain(db))["work"] == expected
        db.execute.assert_awaited_once()
        assert "LIMIT 257" in db.execute.call_args.args[0]
        cursor.close.assert_awaited_once()
    check.assert_not_awaited()


@pytest.mark.asyncio
async def test_total_budget_and_earlier_expiry():
    calls = []

    async def check(identity, request):
        calls.append(identity)
        await asyncio.sleep(0.15)
        return evidence(identity, request)

    db, _ = database([ROW] * 3)
    assert (await asyncio.wait_for(admission(check).drain(db), 0.5))["work"] == "unknown"
    assert len(calls) == 2
    count = 0

    async def expires(identity, request):
        nonlocal count
        count += 1
        if count == 1:
            return replace(
                evidence(identity, request), expires_at=asyncio.get_running_loop().time() + 0.01
            )
        await asyncio.sleep(0.02)
        return evidence(identity, request)

    db, _ = database([ROW] * 2)
    assert (await admission(expires).drain(db))["work"] == "unknown"


@pytest.mark.asyncio
async def test_inflight_change_across_evidence_await():
    entered, finish = asyncio.Event(), asyncio.Event()

    async def check(identity, request):
        entered.set()
        await finish.wait()
        return evidence(identity, request)

    gate = admission(check)
    db, _ = database()
    task = asyncio.create_task(gate.drain(db))
    await entered.wait()
    # Synthetic accounting change representing an admitted lower-level operation.
    gate.inflight += 1
    finish.set()
    assert (await task)["work"] == "active"
    gate.inflight -= 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode,expected",
    [
        ("quiescent", "idle"),
        ("unknown", "unknown"),
        ("active", "active"),
        ("mismatch", "unknown"),
        ("timeout", "unknown"),
        ("unsupported", "unknown"),
        ("db-active", "active"),
    ],
)
async def test_normal_lifecycle_real_channel_dispatch(monkeypatch, mode, expected):
    from atc.providers import registry

    seen, finalized = [], []

    async def inspect(identity, request):
        seen.append((identity, request))
        if mode == "timeout":
            try:
                await asyncio.Event().wait()
            finally:
                finalized.append(True)
        if mode == "mismatch":
            identity = replace(identity, pane="%other")
        state = (
            QuiescenceState(mode)
            if mode in {"quiescent", "unknown", "active"}
            else QuiescenceState.QUIESCENT
        )
        return evidence(identity, request, state)

    monkeypatch.setattr(
        registry,
        "create_provider_runtime",
        lambda name: (
            object() if mode == "unsupported" else SimpleNamespace(inspect_quiescence=inspect)
        ),
    )
    with TemporaryDirectory(prefix="atc-q-", dir="/tmp") as directory:
        path = directory + "/s"
        monkeypatch.setenv("ATC_MAINTENANCE_SOCKET", path)
        monkeypatch.setenv("ATC_MAINTENANCE_OWNER", "7")
        connections = asyncio.Queue()

        def connected(reader, writer):
            connections.put_nowait((reader, writer))

        server = await asyncio.start_unix_server(connected, path)

        @asynccontextmanager
        async def resources(app):
            async with aiosqlite.connect(":memory:") as db:
                app.state.db = db
                await db.execute("CREATE TABLE sessions (status, id, provider, host, tmux_pane)")
                await db.execute(
                    "INSERT INTO sessions VALUES (?, ?, ?, ?, ?)",
                    ("working" if mode == "db-active" else "idle", *ROW[1:]),
                )
                yield

        from pathlib import Path

        from atc.core.home_ownership import HomeLease, own_app

        lease = HomeLease(Path(directory))
        app = own_app(install(FastAPI(lifespan=resources)), lease, mode="normal")
        assert app.state.maintenance.generation == lease.generation
        assert app.state.maintenance.instance_id == lease.instance_id
        error = None
        writer = None
        try:
            async with app.router.lifespan_context(app):
                try:
                    reader, writer = await asyncio.wait_for(connections.get(), 1)
                    gate = app.state.maintenance
                    assert maintenance.active is gate
                    for operation in ("fence", "status"):
                        writer.write(
                            json.dumps(
                                dict(
                                    protocol_version=1,
                                    owner=7,
                                    operation=operation,
                                    identity=[gate.instance_id, gate.generation],
                                )
                            ).encode()
                            + b"\n"
                        )
                        await writer.drain()
                        result = json.loads(await asyncio.wait_for(reader.readline(), 1))
                        assert result["work"] == expected
                        assert result["activation_allowed"] is False
                        assert result["admission_fenced"] is True
                    if mode not in {"unsupported", "db-active"}:
                        assert len(seen) == 2
                        assert all(identity == RetainedRuntime(*ROW[1:]) for identity, _ in seen)
                        assert all(request.generation == gate.generation for _, request in seen)
                        assert seen[0][1].nonce != seen[1][1].nonce
                    if mode == "timeout":
                        assert len(finalized) == 2
                except Exception as exc:
                    error = exc
            assert maintenance.active is None
            if error:
                raise error
        finally:
            if writer:
                writer.close()
                await writer.wait_closed()
            server.close()
            await server.wait_closed()
