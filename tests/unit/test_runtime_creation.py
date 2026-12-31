"""Synthetic creation/lifetime tests. Never launch a provider or tmux process."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import aiosqlite
import pytest
from fastapi import FastAPI

from atc.core import maintenance
from atc.core.maintenance_lifecycle import install
from atc.core.maintenance_shutdown import require_empty_inventory
from atc.providers.codex.creation import CREATION_FORMAT, CodexCreationIdentity
from atc.providers.codex.runtime import CodexRuntime
from atc.runtime import creation
from atc.runtime.creation import creation_scope
from atc.runtime.errors import RuntimeInvocationError
from atc.runtime.models import InstructionRequest, RoleKind, StartRoleRequest
from atc.runtime.service import RuntimeService

IDENTITY = "/synthetic/tmux|123|456|$1|456|%10|789|0"


def request() -> StartRoleRequest:
    return StartRoleRequest(session_id="created", provider_name="codex", role=RoleKind.ACE)


@pytest.mark.parametrize("existing_row", [False, True])
async def test_real_service_creation_registers_shared_app_provenance(existing_row: bool) -> None:
    first, second = RuntimeService(), RuntimeService()
    with (
        creation_scope("home", "generation") as owner,
        patch("atc.providers.codex.runtime.ensure_tmux_session", AsyncMock()),
        patch(
            "atc.runtime.tmux.substrate.run_tmux",
            AsyncMock(side_effect=["", IDENTITY]),
        ) as tmux,
        patch.object(RuntimeService, "_initialize_spawned_session", AsyncMock()),
        patch("atc.providers.codex.runtime.run_tmux", AsyncMock(return_value=IDENTITY)),
        patch("atc.providers.codex.runtime.pane_exists", AsyncMock(return_value=True)),
        patch("atc.providers.codex.runtime.capture_pane_text", AsyncMock(return_value=">")),
    ):
        start = first.spawn_existing_session if existing_row else first.start_ace
        handle = await start(request())
        record = owner.retained(handle)
        assert record is not None
        assert (await second.inspect_session(handle)).details[
            "creation_provenance"
        ] == "retained_tmux_creation"
        assert (record.instance_id, record.generation) == ("home", "generation")
        assert record.provider_identity == CodexCreationIdentity.parse(IDENTITY)
        assert tmux.call_args_list[-1].args[:1] == ("new-window",)
        assert CREATION_FORMAT in tmux.call_args_list[-1].args
        # The DB-first spawn-existing API actually creates a new runtime. Merely
        # reading the same DB fields does not recover the original handle.
        rebuilt = second.handle_from_session_record(
            SimpleNamespace(
                id=handle.session_id,
                provider="codex",
                session_type="ace",
                tmux_session=handle.tmux_session,
                tmux_pane=handle.tmux_pane,
            )
        )
        assert owner.retained(rebuilt) is None
        assert (await second.inspect_session(rebuilt)).details["creation_provenance"] == "unowned"
        second.remember_handle(replace(handle))
        assert owner.retained(second.get_handle(handle.session_id)) is None
        assert owner.retained(handle) is record
    assert owner.closed
    assert owner.retained(handle) is None


@pytest.mark.parametrize(
    "field,value",
    [
        (0, "/synthetic/replaced-socket"),
        (1, "124"),
        (2, "457"),
        (3, "$2"),
        (4, "457"),
        (5, "%11"),
        (6, "790"),
        (7, "1"),
    ],
)
async def test_replaced_tmux_identity_invalidates_without_cleanup(field: int, value: str) -> None:
    with (
        creation_scope("home", "generation") as owner,
        patch("atc.providers.codex.runtime.ensure_tmux_session", AsyncMock()),
        patch("atc.providers.codex.runtime.spawn_window_pane", AsyncMock(return_value=IDENTITY)),
    ):
        handle = await CodexRuntime().start_role(request())
        fields = IDENTITY.split("|")
        fields[field] = value
        with patch(
            "atc.providers.codex.runtime.run_tmux", AsyncMock(return_value="|".join(fields))
        ) as tmux:
            if field == 7:
                with pytest.raises(RuntimeInvocationError):
                    await CodexRuntime().validate_creation(handle)
            else:
                assert not await CodexRuntime().validate_creation(handle)
            assert tmux.call_args.args[:2] == ("-S", "/synthetic/tmux")
            assert "display-message" in tmux.call_args.args
            assert tmux.await_count == 1
        assert owner.retained(handle) is None
        assert not await CodexRuntime().validate_creation(handle)


@pytest.mark.parametrize(
    "field,value",
    [
        ("tmux_pane", "%99"),
        ("session_id", "other"),
        ("provider_name", "other"),
        ("tmux_session", "other"),
        ("role", RoleKind.LEADER),
    ],
)
async def test_unknown_reconstructed_and_mutated_handles_cannot_claim_provenance(
    field: str,
    value: object,
) -> None:
    with (
        creation_scope("home", "generation") as owner,
        patch("atc.providers.codex.runtime.ensure_tmux_session", AsyncMock()),
        patch("atc.providers.codex.runtime.spawn_window_pane", AsyncMock(return_value=IDENTITY)),
        patch("atc.providers.codex.runtime.run_tmux", AsyncMock(return_value=IDENTITY)) as tmux,
    ):
        handle = await CodexRuntime().start_role(request())
        assert await CodexRuntime().validate_creation(handle)
        tmux.reset_mock()
        assert not await CodexRuntime().validate_creation(replace(handle))
        original = getattr(handle, field)
        setattr(handle, field, value)
        assert not await CodexRuntime().validate_creation(handle)
        setattr(handle, field, original)
        assert not await CodexRuntime().validate_creation(handle)
        assert owner.retained(handle) is None
        tmux.assert_not_awaited()


@pytest.mark.parametrize(
    "failure",
    [RuntimeInvocationError("missing"), FileNotFoundError("tmux"), asyncio.CancelledError()],
)
async def test_observation_failure_or_cancellation_invalidates(failure: BaseException) -> None:
    with (
        creation_scope("home", "generation") as owner,
        patch("atc.providers.codex.runtime.ensure_tmux_session", AsyncMock()),
        patch("atc.providers.codex.runtime.spawn_window_pane", AsyncMock(return_value=IDENTITY)),
        patch("atc.providers.codex.runtime.run_tmux", AsyncMock(side_effect=failure)),
    ):
        handle = await CodexRuntime().start_role(request())
        with pytest.raises(type(failure)):
            await CodexRuntime().validate_creation(handle)
        assert owner.retained(handle) is None


async def test_retained_inspection_observes_captured_server_with_duplicate_pane_id() -> None:
    async def tmux(*args: str) -> str:
        retained_server = args[:2] == ("-S", "/synthetic/tmux")
        command = args[2] if retained_server else args[0]
        assert "%10" in args
        if command == "display-message":
            return IDENTITY
        if command == "has-session":
            return ""
        assert command == "capture-pane"
        return "server A output" if retained_server else "server B output"

    with (
        creation_scope("home", "generation") as owner,
        patch("atc.providers.codex.runtime.ensure_tmux_session", AsyncMock()),
        patch("atc.providers.codex.runtime.spawn_window_pane", AsyncMock(return_value=IDENTITY)),
        patch("atc.providers.codex.runtime.run_tmux", side_effect=tmux),
        patch("atc.runtime.tmux.substrate.run_tmux", side_effect=tmux) as observations,
    ):
        handle = await CodexRuntime().start_role(request())
        inspection = await CodexRuntime().inspect_session(handle)
        assert inspection.last_output_excerpt == "server A output"
        assert inspection.details["creation_provenance"] == "retained_tmux_creation"
        assert owner.retained(handle) is not None
        assert all(
            call.args[:2] == ("-S", "/synthetic/tmux") for call in observations.call_args_list
        )
        observations.reset_mock()
        rebuilt = await CodexRuntime().inspect_session(replace(handle))
        assert rebuilt.last_output_excerpt == "server B output"
        assert rebuilt.details["creation_provenance"] == "unowned"
        assert [call.args[0] for call in observations.call_args_list] == [
            "has-session",
            "capture-pane",
        ]


@pytest.mark.parametrize("stage", ["validation", "existence", "capture"])
@pytest.mark.parametrize("failure", ["oserror", "observation", "unexpected", "cancel"])
@pytest.mark.parametrize("replacement", [False, True])
async def test_entire_retained_observation_invalidates_only_original_record(
    stage: str, failure: str, replacement: bool
) -> None:
    entered, resume = asyncio.Event(), asyncio.Event()
    error = {
        "oserror": PermissionError("synthetic subprocess startup"),
        "observation": RuntimeInvocationError("synthetic observation"),
        "unexpected": ValueError("synthetic observation decoding"),
        "cancel": asyncio.CancelledError(),
    }[failure]

    async def fail_observation(*args, **kwargs):
        entered.set()
        await resume.wait()
        raise error

    seam = {
        "validation": "run_tmux",
        "existence": "pane_exists",
        "capture": "capture_pane_text",
    }[stage]
    with (
        creation_scope("home", "generation") as owner,
        patch("atc.providers.codex.runtime.ensure_tmux_session", AsyncMock()),
        patch("atc.providers.codex.runtime.spawn_window_pane", AsyncMock(return_value=IDENTITY)),
        patch("atc.providers.codex.runtime.run_tmux", AsyncMock(return_value=IDENTITY)),
        patch("atc.providers.codex.runtime.pane_exists", AsyncMock(return_value=True)),
        patch("atc.providers.codex.runtime.capture_pane_text", AsyncMock(return_value=">")),
    ):
        handle = await CodexRuntime().start_role(request())
        old = owner.retained(handle)
        with patch(f"atc.providers.codex.runtime.{seam}", side_effect=fail_observation):
            task = asyncio.create_task(CodexRuntime().inspect_session(handle))
            try:
                await asyncio.wait_for(entered.wait(), timeout=1)
                if replacement:
                    # Replace while the old observation is suspended, even using
                    # the same handle object: invalidation must compare records.
                    owner.register(handle, CodexCreationIdentity.parse(IDENTITY))
                    new = owner.retained(handle)
                    assert new is not None and new is not old
                if failure == "cancel":
                    task.cancel()
                else:
                    resume.set()
                with pytest.raises(type(error)) as raised:
                    await task
                if failure != "cancel":
                    assert raised.value is error
                assert task.cancelled() is (failure == "cancel")
                assert owner.retained(handle) is (new if replacement else None)
            finally:
                if not task.done():
                    task.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await task


async def test_recreation_replaces_provenance_and_old_scope_cannot_be_adopted() -> None:
    with (
        patch("atc.providers.codex.runtime.ensure_tmux_session", AsyncMock()),
        patch("atc.providers.codex.runtime.spawn_window_pane", AsyncMock(return_value=IDENTITY)),
    ):
        with creation_scope("home", "one") as owner:
            old = await CodexRuntime().start_role(request())
            new = await CodexRuntime().start_role(request())
            assert owner.retained(old) is None
            assert owner.retained(new) is not None
        with creation_scope("home", "two") as other:
            assert other.retained(new) is None
            assert not await CodexRuntime().validate_creation(new)


async def test_unusable_creation_response_does_not_register_or_clean_up() -> None:
    with (
        creation_scope("home", "generation") as owner,
        patch("atc.providers.codex.runtime.ensure_tmux_session", AsyncMock()),
        patch("atc.providers.codex.runtime.spawn_window_pane", AsyncMock(return_value="%10")),
        patch("atc.providers.codex.runtime.run_tmux", AsyncMock()) as tmux,
    ):
        with pytest.raises(RuntimeInvocationError, match="identity_unavailable"):
            await CodexRuntime().start_role(request())
        assert owner._records == {}
        tmux.assert_not_awaited()


async def test_inspection_consumes_provenance_but_does_not_prove_cleanup() -> None:
    with (
        creation_scope("home", "generation"),
        patch("atc.providers.codex.runtime.ensure_tmux_session", AsyncMock()),
        patch("atc.providers.codex.runtime.spawn_window_pane", AsyncMock(return_value=IDENTITY)),
        patch("atc.providers.codex.runtime.run_tmux", AsyncMock(return_value=IDENTITY)) as tmux,
        patch("atc.providers.codex.runtime.pane_exists", AsyncMock(return_value=True)),
        patch("atc.providers.codex.runtime.capture_pane_text", AsyncMock(return_value=">")),
    ):
        handle = await CodexRuntime().start_role(request())
        inspection = await CodexRuntime().inspect_session(handle)
        assert inspection.details["creation_provenance"] == "retained_tmux_creation"
        assert "cleanup" not in repr(inspection.details)
        tmux.assert_awaited_once()
        rebuilt = replace(handle)
        assert (await CodexRuntime().inspect_session(rebuilt)).details[
            "creation_provenance"
        ] == "unowned"


async def test_retained_creation_never_satisfies_populated_shutdown_inventory() -> None:
    with (
        creation_scope("home", "generation") as owner,
        patch("atc.providers.codex.runtime.ensure_tmux_session", AsyncMock()),
        patch("atc.providers.codex.runtime.spawn_window_pane", AsyncMock(return_value=IDENTITY)),
    ):
        handle = await CodexRuntime().start_role(request())
        async with aiosqlite.connect(":memory:") as db:
            await db.execute("CREATE TABLE sessions(id)")
            await db.execute("CREATE TABLE provider_helper_runs(id)")
            await db.execute("INSERT INTO sessions VALUES (?)", (handle.session_id,))
            with pytest.raises(maintenance.MaintenanceRefused, match="shutdown_unavailable"):
                await require_empty_inventory(db)
            assert owner.retained(handle) is not None
            async with db.execute("SELECT id FROM sessions") as cursor:
                assert await cursor.fetchall() == [(handle.session_id,)]


async def test_adapter_start_and_input_obey_existing_fence(monkeypatch: pytest.MonkeyPatch) -> None:
    gate = maintenance.Admission("home", "generation")
    monkeypatch.setattr(maintenance, "active", gate)
    gate.fence("home", "generation")
    with (
        patch("atc.providers.codex.runtime.ensure_tmux_session", AsyncMock()) as ensure,
        patch("atc.providers.codex.runtime.TmuxSessionRunner") as runner,
    ):
        with pytest.raises(maintenance.MaintenanceRefused):
            await CodexRuntime().start_role(request())
        # A synthetic handle needs no registration to verify admission refusal.
        handle = RuntimeService().handle_from_session_record(
            SimpleNamespace(id="unknown", provider="codex")
        )
        with pytest.raises(maintenance.MaintenanceRefused):
            await CodexRuntime().send_instruction(
                handle, InstructionRequest(session_id="unknown", message="x")
            )
        with pytest.raises(maintenance.MaintenanceRefused):
            await CodexRuntime().resolve_startup_prompt(handle, SimpleNamespace())
        with pytest.raises(maintenance.MaintenanceRefused):
            await CodexRuntime().submit_pending_prompt(handle, SimpleNamespace())
        ensure.assert_not_awaited()
        runner.assert_not_called()


@pytest.mark.parametrize("fail", [False, True])
async def test_normal_lifespan_installs_and_invalidates_without_cleanup_claim(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    fail: bool,
) -> None:
    monkeypatch.setenv("ATC_HOME", str(tmp_path))
    monkeypatch.setattr(maintenance, "active", None)

    @asynccontextmanager
    async def resources(app):
        assert creation.active is app.state.runtime_creations
        yield
        if fail:
            raise RuntimeError("synthetic_finalizer_failed")

    app = install(FastAPI(lifespan=resources))
    with (
        patch("atc.core.owned_transport.start", return_value=None),
        patch("atc.providers.codex.runtime.ensure_tmux_session", AsyncMock()),
        patch("atc.providers.codex.runtime.spawn_window_pane", AsyncMock(return_value=IDENTITY)),
        patch.object(RuntimeService, "_initialize_spawned_session", AsyncMock()),
    ):
        try:
            async with app.router.lifespan_context(app):
                owner = creation.active
                assert owner is not None
                assert owner.generation == app.state.maintenance.generation
                handle = await RuntimeService().start_ace(request())
                assert owner.retained(handle) is not None
                with (
                    pytest.raises(RuntimeError, match="already_installed"),
                    creation_scope("another", "generation"),
                ):
                    pass
        except RuntimeError as exc:
            assert fail and str(exc) == "synthetic_finalizer_failed"
    assert creation.active is None
    assert owner.closed
    assert app.state.maintenance.fenced
    # Failed app shutdown still retains the authoritative maintenance owner.
    assert (maintenance.active is app.state.maintenance) is fail
