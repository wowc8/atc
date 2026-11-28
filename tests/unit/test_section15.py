"""Token reporting remains active; legacy budgets cannot constrain execution."""

from __future__ import annotations

import argparse
import json
from unittest.mock import AsyncMock, patch

import pytest

from atc.core.events import EventBus
from atc.state.db import (
    _SCHEMA_SQL,
    create_project,
    create_session,
    get_connection,
    run_migrations,
    upsert_project_budget,
)
from atc.tower.controller import TowerController
from atc.tracking.tokens import TokenTracker


@pytest.fixture
async def db():
    """In-memory database with full schema."""
    await run_migrations(":memory:")
    async with get_connection(":memory:") as conn:
        await conn.executescript(_SCHEMA_SQL)
        await conn.commit()
        yield conn


@pytest.fixture
def event_bus() -> EventBus:
    return EventBus()


@pytest.mark.asyncio
class TestBudgetsRemoved:
    @pytest.mark.parametrize("legacy_status", ["warn", "exceeded"])
    async def test_legacy_limits_and_events_do_not_block_goals(
        self, db, event_bus, legacy_status
    ) -> None:
        project = await create_project(db, "legacy-budget")
        await upsert_project_budget(db, project.id, daily_token_limit=1)
        await db.execute(
            "UPDATE project_budgets SET current_status = ? WHERE project_id = ?",
            (legacy_status, project.id),
        )
        await db.commit()
        tower = TowerController(db, event_bus)
        await event_bus.publish("budget_warning", {"project_id": project.id})
        await event_bus.publish("budget_exceeded", {"project_id": project.id})
        # Stop at the provider boundary: no actual sessions/services are launched.
        with patch("atc.tower.controller.start_leader", new_callable=AsyncMock) as start:
            start.return_value = "leader-test"
            await tower.submit_goal(project.id, "continue despite old limits")
        start.assert_awaited_once()

    async def test_usage_above_legacy_limit_is_recorded_without_pausing(
        self, db, event_bus
    ) -> None:
        project = await create_project(db, "usage-with-old-limit")
        session = await create_session(db, project.id, "ace", "ace-1", status="working")
        await upsert_project_budget(db, project.id, daily_token_limit=1)
        tracker = TokenTracker(db, event_bus)
        await tracker.record_explicit(
            session.id, input_tokens=1000, output_tokens=200, model="claude-sonnet-4-6"
        )
        row = await (
            await db.execute("SELECT status FROM sessions WHERE id = ?", (session.id,))
        ).fetchone()
        assert row["status"] == "working"
        row = await (
            await db.execute(
                "SELECT SUM(input_tokens + output_tokens) FROM usage_events WHERE project_id = ?",
                (project.id,),
            )
        ).fetchone()
        assert row[0] == 1200


@pytest.mark.asyncio
class TestExplicitTokenReporting:
    async def test_record_explicit_writes_usage_event(self, db, event_bus) -> None:
        project = await create_project(db, "proj-explicit")
        session = await create_session(db, project.id, "ace", "ace-1")

        tracker = TokenTracker(db, event_bus)
        await tracker.record_explicit(
            session.id,
            input_tokens=1000,
            output_tokens=200,
            model="claude-sonnet-4-6",
        )

        cursor = await db.execute("SELECT * FROM usage_events WHERE session_id = ?", (session.id,))
        rows = await cursor.fetchall()
        assert len(rows) == 1
        assert rows[0]["event_type"] == "ai_tokens"
        assert rows[0]["input_tokens"] == 1000
        assert rows[0]["output_tokens"] == 200

    async def test_record_explicit_marks_session_as_explicit(self, db, event_bus) -> None:
        project = await create_project(db, "proj-mark")
        session = await create_session(db, project.id, "ace", "ace-1")

        tracker = TokenTracker(db, event_bus)
        assert session.id not in tracker._has_explicit_reporting

        await tracker.record_explicit(
            session.id,
            input_tokens=100,
            output_tokens=50,
            model="claude-sonnet-4-6",
        )
        assert session.id in tracker._has_explicit_reporting

    async def test_poll_skips_explicit_session(self, db, event_bus, tmp_path) -> None:
        project = await create_project(db, "proj-skip")
        session = await create_session(db, project.id, "ace", "ace-1", status="working")

        stats = tmp_path / "stats-cache.json"
        stats.write_text(
            json.dumps(
                {"models": {"claude-sonnet-4-6": {"input_tokens": 500, "output_tokens": 100}}}
            )
        )

        tracker = TokenTracker(db, event_bus, stats_path=stats)
        tracker._has_explicit_reporting.add(session.id)
        tracker._last_snapshot = {
            "models": {"claude-sonnet-4-6": {"input_tokens": 0, "output_tokens": 0}}
        }

        await tracker._poll_once()

        cursor = await db.execute(
            "SELECT COUNT(*) FROM usage_events WHERE session_id = ?", (session.id,)
        )
        row = await cursor.fetchone()
        assert row[0] == 0

    async def test_tokens_reported_event_triggers_record_explicit(self, db, event_bus) -> None:
        project = await create_project(db, "proj-event")
        session = await create_session(db, project.id, "ace", "ace-1")

        tracker = TokenTracker(db, event_bus)
        await event_bus.publish(
            "tokens_reported",
            {
                "session_id": session.id,
                "input_tokens": 200,
                "output_tokens": 80,
                "model": "claude-sonnet-4-6",
            },
        )

        assert session.id in tracker._has_explicit_reporting
        cursor = await db.execute(
            "SELECT COUNT(*) FROM usage_events WHERE session_id = ?", (session.id,)
        )
        row = await cursor.fetchone()
        assert row[0] == 1


class TestTowerTokensCli:
    def test_tokens_command_posts_to_correct_endpoint(self) -> None:
        """_handle_tokens must POST to /api/tower/tokens with all fields."""
        from atc.cli.tower import _handle_tokens

        args = argparse.Namespace(
            api="http://127.0.0.1:8420",
            session_id="sess-abc",
            input_tokens=1000,
            output_tokens=250,
            model="claude-sonnet-4-6",
        )

        captured_url: list[str] = []
        captured_payload: list[dict] = []

        def fake_post_json(url: str, payload: dict) -> int:
            captured_url.append(url)
            captured_payload.append(payload)
            return 0

        with patch("atc.cli.tower._post_json", side_effect=fake_post_json):
            result = _handle_tokens(args)

        assert result == 0
        assert captured_url[0] == "http://127.0.0.1:8420/api/tower/tokens"
        assert captured_payload[0] == {
            "session_id": "sess-abc",
            "input_tokens": 1000,
            "output_tokens": 250,
            "model": "claude-sonnet-4-6",
        }

    def test_tokens_command_registered_in_cli(self) -> None:
        from atc.cli import tower as tower_cli

        parser = argparse.ArgumentParser()
        subparsers = parser.add_subparsers()
        tower_cli.register(subparsers)

        args = parser.parse_args(
            [
                "tower",
                "tokens",
                "sess-123",
                "500",
                "100",
                "claude-sonnet-4-6",
            ]
        )
        assert args.session_id == "sess-123"
        assert args.input_tokens == 500
        assert args.output_tokens == 100
        assert args.model == "claude-sonnet-4-6"
