"""Execute the production lifespan callback, not a copied simulation."""

from __future__ import annotations

import ast
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from atc.config import TowerConfig
from atc.tower.controller import TowerState


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "enabled,auto_start,expected",
    [(False, False, 0), (False, True, 0), (True, False, 0), (True, True, 1)],
)
async def test_production_autostart_honors_config(
    enabled: bool, auto_start: bool, expected: int
) -> None:
    source = Path(__file__).parents[2] / "src/atc/api/app.py"
    tree = ast.parse(source.read_text())
    callback = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.AsyncFunctionDef) and n.name == "_auto_start_tower"
    )
    controller = SimpleNamespace(
        _current_session_id=None, _state=TowerState.IDLE, start_session=AsyncMock()
    )
    namespace = {
        "settings": SimpleNamespace(tower=TowerConfig(enabled=enabled, auto_start=auto_start)),
        "tower_controller": controller,
        "TowerState": TowerState,
        "db": object(),
        "logger": logging.getLogger(__name__),
    }
    exec(compile(ast.Module(body=[callback], type_ignores=[]), str(source), "exec"), namespace)
    with patch("atc.state.db.list_projects", AsyncMock(return_value=[object()])):
        await namespace["_auto_start_tower"]()
    assert controller.start_session.await_count == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "enabled,auto_start", [(False, False), (False, True), (True, False), (True, True)]
)
@pytest.mark.parametrize("agents_paused", [False, True])
async def test_status_exposes_authoritative_autostart_policy(
    enabled: bool, auto_start: bool, agents_paused: bool
) -> None:
    from atc.api.routers.tower import tower_status

    cursor = SimpleNamespace(fetchone=AsyncMock(return_value=(0,)))
    db = SimpleNamespace(execute=AsyncMock(return_value=cursor))
    tower = SimpleNamespace(
        get_status=lambda: {
            "state": "idle",
            "current_goal": None,
            "current_project_id": None,
            "current_session_id": None,
        }
    )
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                settings=SimpleNamespace(tower=TowerConfig(enabled=enabled, auto_start=auto_start)),
                tower_controller=tower,
                agents_paused=agents_paused,
            )
        )
    )
    with (
        patch("atc.api.routers.tower._get_db", AsyncMock(return_value=db)),
        patch("atc.api.routers.tower._get_tower", return_value=tower),
    ):
        result = await tower_status(request)
    assert result.auto_start_allowed is (enabled and auto_start and not agents_paused)
