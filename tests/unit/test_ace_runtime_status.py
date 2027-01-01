"""Paused cold-start projections and explicit Start must not invent a runtime."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from starlette.requests import Request

from atc.api.routers.aces import list_aces
from atc.runtime.availability import runtime_availability
from atc.session.ace import start_ace
from atc.state import db as db_ops


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "alive,expected", [(False, "disconnected"), (True, "working"), (None, "error")]
)
async def test_paused_cold_start_projects_runtime_without_mutating_history(alive, expected):
    async with db_ops.get_connection(":memory:") as conn:
        await conn.executescript(db_ops._SCHEMA_SQL)
        project = await db_ops.create_project(conn, "paused")
        session = await db_ops.create_session(
            conn, project.id, "ace", "worker", provider="codex", status="working"
        )
        request = Request(
            {
                "type": "http",
                "app": SimpleNamespace(state=SimpleNamespace(db=conn, agents_paused=True)),
            }
        )
        with patch(
            "atc.runtime.availability.RuntimeService.inspect_session_record",
            new=AsyncMock(side_effect=RuntimeError("provider unavailable"))
            if alive is None
            else AsyncMock(return_value=SimpleNamespace(alive=alive)),
        ) as inspect:
            (response,) = await list_aces(project.id, request)
        assert response.status == expected
        assert response.persisted_status == "working"
        assert response.agents_paused is True
        assert inspect.call_args.args[0].provider == "codex"
        assert (await db_ops.get_session(conn, session.id)).status == "working"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "inspection",
    [
        RuntimeError("unknown provider"),
        SimpleNamespace(alive=True, details={"creation_provenance": "unowned"}),
    ],
)
async def test_ambiguous_provider_runtime_stays_unknown(inspection):
    mock = (
        AsyncMock(side_effect=inspection)
        if isinstance(inspection, Exception)
        else AsyncMock(return_value=inspection)
    )
    with patch("atc.runtime.availability.RuntimeService.inspect_session_record", new=mock):
        assert await runtime_availability(SimpleNamespace(provider="unknown")) == "unknown"


@pytest.mark.asyncio
@pytest.mark.parametrize("availability", ["available", "unavailable", "unknown"])
async def test_manual_start_checks_fresh_runtime_before_status_write(availability):
    session = SimpleNamespace(status="idle", id="ace")
    with (
        patch("atc.session.ace.db_ops.get_session", new=AsyncMock(return_value=session)),
        patch(
            "atc.runtime.availability.runtime_availability",
            new=AsyncMock(return_value=availability),
        ) as inspect,
        patch("atc.session.ace.db_ops.update_session_status", new=AsyncMock()) as update,
        patch("atc.session.ace._spawn_provider_session", new=AsyncMock()) as spawn,
    ):
        if availability == "available":
            await start_ace(object(), "ace")
            update.assert_awaited_once()
        else:
            with pytest.raises(RuntimeError, match=f"runtime {availability}"):
                await start_ace(object(), "ace")
            update.assert_not_awaited()
        inspect.assert_awaited_once_with(session)
        spawn.assert_not_awaited()
