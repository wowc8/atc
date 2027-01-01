"""Read-only runtime availability; never process-exit or recovery authority."""

from __future__ import annotations

import asyncio
import logging
from typing import Literal

from atc.runtime.service import RuntimeService

logger = logging.getLogger(__name__)
LeaderRuntimeStatus = Literal["available", "unavailable", "unknown"]


async def leader_runtime_status(session: object | None) -> LeaderRuntimeStatus:
    """Inspect the runtime binding, not historical workflow status.

    Unavailable means this binding cannot serve a Leader, NOT that a historical
    process exited. No lifecycle cleanup, adoption or marker mutation is allowed.
    A reader's presence/absence alone is not process liveness either.
    """
    if session is None or not getattr(session, "tmux_pane", None):
        return "unavailable"
    try:
        inspection = await asyncio.wait_for(
            RuntimeService().inspect_session_record(session), timeout=3.0
        )
    except Exception:
        logger.warning("Leader runtime availability inspection failed", exc_info=True)
        return "unknown"
    if inspection.alive:
        # A recycled pane ID is not a verified current-generation Leader.
        details = getattr(inspection, "details", {})
        if details.get("creation_provenance") == "unowned":
            return "unknown"
        return "available"
    return "unavailable"
