"""Budget controls are gone, without removing persisted usage or reporting routes."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from atc.api.routers import projects, usage
from atc.config import load_settings
from atc.core.events import EventBus
from atc.state import db as db_ops
from atc.tracking.tokens import TokenTracker


def test_legacy_config_is_ignored_but_token_tracking_is_preserved(tmp_path) -> None:
    (tmp_path / "config.yaml").write_text(
        "budget:\n  check_interval_seconds: 1\n"
        "token_tracker:\n  poll_interval_seconds: 17\n  codex_enabled: true\n"
    )
    settings = load_settings(tmp_path)
    assert "budget" not in settings.model_dump()
    assert settings.token_tracker.poll_interval_seconds == 17
    assert settings.token_tracker.codex_enabled is True


@pytest.mark.asyncio
async def test_budget_routes_removed_and_usage_routes_still_report_tokens(tmp_path) -> None:
    path = str(tmp_path / "legacy.db")
    await db_ops.run_migrations(path)
    async with db_ops.get_connection(path) as db:
        project = await db_ops.create_project(db, "legacy")
        session = await db_ops.create_session(db, project.id, "ace", "ace-1", status="working")
        await db_ops.upsert_project_budget(db, project.id, daily_token_limit=1)
        await db_ops.update_project_budget_status(db, project.id, "exceeded")
        await TokenTracker(db, EventBus()).record_explicit(
            session.id, input_tokens=1000, output_tokens=200, model="test-model"
        )
    # An upgrade/reopen must preserve both the inert legacy row and usage history.
    await db_ops.run_migrations(path)
    async with db_ops.get_connection(path) as db:
        app = FastAPI()
        app.state.db = db
        app.include_router(projects.router, prefix="/api/projects")
        app.include_router(usage.router, prefix="/api/usage")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            for method, suffix in [("GET", ""), ("PUT", ""), ("POST", "/reset")]:
                response = await client.request(
                    method, f"/api/projects/{project.id}/budget{suffix}"
                )
                assert response.status_code == 404
            summary = await client.get("/api/usage/summary")
            assert summary.status_code == 200
            assert summary.json()["today_tokens"] == 1200
            assert summary.json()["month_tokens"] == 1200
            tokens = await client.get(f"/api/usage/tokens?project_id={project.id}&period=7d")
            assert tokens.status_code == 200
            assert sum(row["input_tokens"] for row in tokens.json()) == 1000
            assert sum(row["output_tokens"] for row in tokens.json()) == 200
        legacy = await db_ops.get_project_budget(db, project.id)
        assert legacy is not None
        assert legacy.daily_token_limit == 1
        assert legacy.current_status == "exceeded"
        current = await db_ops.get_session(db, session.id)
        assert current is not None
        assert current.status == "working"
