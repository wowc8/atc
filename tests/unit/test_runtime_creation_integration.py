"""Actual Ace -> transient service -> provider observations; no external execution."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import aiosqlite
import pytest

from atc.providers.claude_code.runtime import ClaudeCodeRuntime
from atc.providers.codex.runtime import CodexRuntime
from atc.runtime.creation import creation_scope
from atc.runtime.errors import RuntimeInvocationError
from atc.runtime.models import RoleKind, StartRoleRequest
from atc.runtime.service import RuntimeService
from atc.session.ace import verify_alive

IDENTITY = "/synthetic/tmux|123|456|$1|456|%10|789|0"


def request() -> StartRoleRequest:
    return StartRoleRequest(session_id="created", provider_name="codex", role=RoleKind.ACE)


class Execution:
    def __init__(self) -> None:
        self.identity = IDENTITY
        self.failure: BaseException | None = None
        self.stage = "display-message"
        self.entered = asyncio.Event()
        self.resume = asyncio.Event()
        self.observed: list[tuple[object, object]] = []
        self.calls: list[tuple[str, ...]] = []

    async def run(self, *args: str) -> str:
        self.calls.append(args)
        command = args[2] if args[0] == "-S" else args[0]
        if self.failure is not None and command == self.stage:
            failure = self.failure
            self.entered.set()
            await self.resume.wait()
            raise failure
        if command in {"new-window", "display-message"}:
            return self.identity
        if command == "capture-pane":
            return ">"
        assert command in {"has-session", "set-option"}
        return ""


@pytest.fixture
async def path():
    execution = Execution()
    inspect = CodexRuntime.inspect_session
    inspect_claude = ClaudeCodeRuntime.inspect_session

    async def observe(provider, handle):
        implementation = inspect if isinstance(provider, CodexRuntime) else inspect_claude
        result = await implementation(provider, handle)
        execution.observed.append((handle, result))
        return result

    with (
        patch("atc.runtime.tmux.substrate.run_tmux", side_effect=execution.run),
        patch("atc.providers.codex.runtime.run_tmux", side_effect=execution.run),
        patch.object(CodexRuntime, "inspect_session", observe),
        patch.object(ClaudeCodeRuntime, "inspect_session", observe),
        patch("atc.runtime.service._STARTUP_INITIAL_DELAY_SECONDS", 0),
        patch("atc.runtime.service._STARTUP_FINAL_DELAY_SECONDS", 0),
    ):
        async with aiosqlite.connect(":memory:") as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute(
                "CREATE TABLE sessions (id, project_id, session_type, name, status, "
                "provider, tmux_session, tmux_pane)"
            )
            await conn.execute(
                "INSERT INTO sessions VALUES "
                "('created', 'project', 'ace', 'ace', 'idle', 'codex', 'atc', '%10')"
            )
            yield conn, execution


def assert_provenance(execution: Execution, expected: str) -> object:
    handle, inspection = execution.observed[-1]
    assert inspection.details.get("creation_provenance", "unowned") == expected
    return handle


async def test_ace_resolves_original_creation_across_transient_services(path) -> None:
    conn, execution = path
    with creation_scope("home", "generation") as owner:
        original = await RuntimeService().start_ace(request())
        execution.calls.clear()
        assert (await verify_alive(conn, "created")).ok
        assert assert_provenance(execution, "retained_tmux_creation") is original
        assert owner.retained(original) is not None
        assert all(args[:2] == ("-S", "/synthetic/tmux") for args in execution.calls)
        # Reconstruction and remember still confer nothing, even after resolution.
        from atc.state.db import get_session

        service = RuntimeService()
        rebuilt = service.handle_from_session_record(await get_session(conn, "created"))
        assert rebuilt is not original
        assert owner.retained(rebuilt) is None


@pytest.mark.parametrize(
    "column,value",
    [
        ("id", "unknown"),
        ("provider", "claude_code"),
        ("session_type", "leader"),
        ("tmux_session", "other"),
        ("tmux_pane", "%99"),
    ],
)
async def test_mutated_db_target_does_not_resolve(path, column: str, value: str) -> None:
    conn, execution = path
    with creation_scope("home", "generation") as owner:
        original = await RuntimeService().start_ace(request())
        await conn.execute(f"UPDATE sessions SET {column} = ?", (value,))
        assert (await verify_alive(conn, value if column == "id" else "created")).ok
        assert assert_provenance(execution, "unowned") is not original
        assert owner.retained(original) is not None


@pytest.mark.parametrize("reason", ["unknown", "failed", "unregistered", "replacement", "ended"])
async def test_unresolved_creations_stay_unowned(path, reason: str) -> None:
    conn, execution = path
    with creation_scope("home", "one") as owner:
        if reason == "failed":
            execution.identity = "%10"
            with pytest.raises(RuntimeInvocationError):
                await RuntimeService().start_ace(request())
            execution.identity = IDENTITY
        elif reason != "unknown":
            original = await RuntimeService().start_ace(request())
            if reason == "unregistered":
                owner.invalidate(owner.retained(original))
            elif reason == "replacement":
                execution.identity = IDENTITY.replace("%10", "%11")
                replacement = await RuntimeService().start_ace(request())
                assert owner.retained(original) is None
                assert owner.retained(replacement) is not None
            elif reason == "ended":
                owner.close()
        assert (await verify_alive(conn, "created")).ok
        assert_provenance(execution, "unowned")
    with creation_scope("other-home", "two"):
        assert (await verify_alive(conn, "created")).ok
        assert_provenance(execution, "unowned")


@pytest.mark.parametrize("stage", ["display-message", "has-session", "capture-pane"])
@pytest.mark.parametrize("cancel", [False, True])
async def test_ace_observation_failure_preserves_concurrent_replacement(
    path, stage, cancel
) -> None:
    conn, execution = path
    with creation_scope("home", "generation") as owner:
        original = await RuntimeService().start_ace(request())
        execution.stage = stage
        error = PermissionError("synthetic observation failed")
        execution.failure = error
        task = asyncio.create_task(verify_alive(conn, "created"))
        try:
            await asyncio.wait_for(execution.entered.wait(), 1)
            execution.failure = None
            replacement = await RuntimeService().start_ace(request())
            record = owner.retained(replacement)
            assert record is not None
            if cancel:
                task.cancel()
            else:
                execution.resume.set()
            with pytest.raises(asyncio.CancelledError if cancel else PermissionError) as raised:
                await task
            if not cancel:
                assert raised.value is error
            assert task.cancelled() is cancel
            assert owner.retained(original) is None
            assert owner.retained(replacement) is record
            assert (await verify_alive(conn, "created")).ok
            assert assert_provenance(execution, "retained_tmux_creation") is replacement
        finally:
            if not task.done():
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task


@pytest.mark.parametrize(
    "field,value",
    [
        ("session_id", "other"),
        ("provider_name", "other"),
        ("role", RoleKind.LEADER),
        ("transport", "other"),
        ("tmux_session", "other"),
        ("tmux_pane", "%99"),
    ],
)
async def test_mutated_original_cannot_be_recovered_from_unchanged_row(path, field, value) -> None:
    conn, execution = path
    with creation_scope("home", "generation") as owner:
        original = await RuntimeService().start_ace(request())
        previous = getattr(original, field)
        setattr(original, field, value)
        assert (await verify_alive(conn, "created")).ok
        assert_provenance(execution, "unowned")
        setattr(original, field, previous)
        assert owner.retained(original) is None
        assert (await verify_alive(conn, "created")).ok
        assert_provenance(execution, "unowned")


async def test_ace_resolved_original_still_requires_live_provider_identity(path) -> None:
    conn, execution = path
    with creation_scope("home", "generation") as owner:
        original = await RuntimeService().start_ace(request())
        execution.identity = IDENTITY.replace("|789|", "|790|")
        with pytest.raises(RuntimeInvocationError, match="identity_changed"):
            await verify_alive(conn, "created")
        assert owner.retained(original) is None
        assert (await verify_alive(conn, "created")).ok
        assert_provenance(execution, "unowned")
