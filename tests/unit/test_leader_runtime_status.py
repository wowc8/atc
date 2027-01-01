"""Historical Leader state must not masquerade as a live runtime after recovery."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from starlette.requests import Request

from atc.api.routers.projects import get_leader
from atc.state import db as db_ops


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "paused,alive,expected",
    [
        (True, False, "idle"),
        (True, True, "managing"),
        (False, True, "managing"),
        (False, False, "idle"),
    ],
)
async def test_manager_projects_live_status_without_repair(paused, alive, expected):
    async with db_ops.get_connection(":memory:") as conn:
        await conn.executescript(db_ops._SCHEMA_SQL)
        project = await db_ops.create_project(conn, "recovery")
        leader = await db_ops.create_leader(conn, project.id, goal="preserve goal")
        session = await db_ops.create_session(
            conn, project.id, "manager", "leader", provider="codex", status="working"
        )
        await conn.execute(
            "UPDATE leaders SET status='managing', session_id=? WHERE id=?", (session.id, leader.id)
        )
        await conn.execute("UPDATE sessions SET tmux_pane='%old' WHERE id=?", (session.id,))
        await conn.commit()
        state = SimpleNamespace(db=conn, agents_paused=paused)
        request = Request({"type": "http", "app": SimpleNamespace(state=state)})
        with patch(
            "atc.runtime.availability.RuntimeService.inspect_session_record",
            new=AsyncMock(return_value=SimpleNamespace(alive=alive)),
        ):
            response = await get_leader(project.id, request)
        assert response.status == expected
        assert response.persisted_status == "managing"
        assert response.runtime_status == ("available" if alive else "unavailable")
        assert response.session_id == session.id
        assert response.goal == "preserve goal"
        persisted = await db_ops.get_leader_by_project(conn, project.id)
        assert persisted.status == "managing"
        assert persisted.session_id == session.id
        assert (await db_ops.get_session(conn, session.id)).status == "working"


@pytest.mark.asyncio
async def test_inspection_error_is_unknown_not_exit():
    from atc.leader.runtime_status import leader_runtime_status

    with patch(
        "atc.runtime.availability.RuntimeService.inspect_session_record",
        new=AsyncMock(side_effect=RuntimeError("unavailable")),
    ):
        assert await leader_runtime_status(SimpleNamespace(tmux_pane="%old")) == "unknown"


@pytest.mark.asyncio
async def test_unowned_live_pane_is_not_current_generation_truth():
    from atc.leader.runtime_status import leader_runtime_status

    with patch(
        "atc.runtime.availability.RuntimeService.inspect_session_record",
        new=AsyncMock(
            return_value=SimpleNamespace(alive=True, details={"creation_provenance": "unowned"})
        ),
    ):
        assert await leader_runtime_status(SimpleNamespace(tmux_pane="%recycled")) == "unknown"


@pytest.mark.asyncio
@pytest.mark.parametrize("availability", ["available", "unavailable", "unknown"])
@pytest.mark.parametrize("historical_status", ["working", "error", "disconnected"])
@pytest.mark.parametrize("existing_provider", ["codex", "claude_code"])
async def test_explicit_start_reuse_checks_runtime_not_db_status(
    availability, historical_status, existing_provider
):
    from atc.leader.leader import start_leader

    conn = SimpleNamespace(execute=AsyncMock(), commit=AsyncMock())
    session = SimpleNamespace(id="historical", status=historical_status, provider=existing_provider)
    with (
        patch(
            "atc.leader.leader.db_ops.get_leader_by_project",
            new=AsyncMock(return_value=SimpleNamespace(session_id="historical")),
        ),
        patch("atc.leader.leader.db_ops.get_project", new=AsyncMock(return_value=None)),
        patch("atc.leader.leader.db_ops.get_session", new=AsyncMock(return_value=session)),
        patch(
            "atc.leader.leader._current_provider_config",
            return_value=SimpleNamespace(default="codex"),
        ),
        patch(
            "atc.leader.runtime_status.leader_runtime_status",
            new=AsyncMock(return_value=availability),
        ),
        patch(
            "atc.leader.leader.db_ops.create_session",
            new=AsyncMock(side_effect=RuntimeError("new session boundary")),
        ) as create,
    ):
        if availability == "available" and existing_provider == "codex":
            assert await start_leader(conn, "project") == "historical"
            create.assert_not_awaited()
        else:
            match = (
                "new session boundary"
                if availability == "unavailable"
                else "previous provider"
                if availability == "available"
                else "status unknown"
            )
            with pytest.raises(RuntimeError, match=match):
                await start_leader(conn, "project")
            assert create.await_count == (1 if availability == "unavailable" else 0)
        conn.execute.assert_not_awaited()
        conn.commit.assert_not_awaited()
