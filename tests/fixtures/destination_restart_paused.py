"""Execute real ordinary restart lifespan; fail if automatic launch seams run."""

import asyncio
from unittest.mock import AsyncMock, patch

from atc.api.app import create_app


async def main():
    app = create_app()
    assert app.state.agents_paused is True
    assert not getattr(app.state, "replacement_pending", False)
    smoke = AsyncMock(side_effect=AssertionError("smoke launched"))
    reconnect = AsyncMock(side_effect=AssertionError("reconnect launched"))
    tower = AsyncMock(side_effect=AssertionError("tower launched"))
    with (
        patch("atc.core.health.run_startup_smoke_test", smoke),
        patch("atc.session.reconnect.reconnect_all", reconnect),
        patch("atc.tower.session.start_tower_session", tower),
    ):
        async with app.router.lifespan_context(app):
            await asyncio.sleep(0.05)
        smoke.assert_not_called()
        reconnect.assert_not_called()
        tower.assert_not_called()


asyncio.run(main())
