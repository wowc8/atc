"""Read-only binding availability, never historical process-exit authority."""

from __future__ import annotations

import asyncio
import logging
from typing import Literal

from atc.runtime.service import RuntimeService

logger = logging.getLogger(__name__)
RuntimeAvailability = Literal["available", "unavailable", "unknown"]


async def runtime_availability(session: object | None) -> RuntimeAvailability:
    """Inspect the row's provider binding without restore, adoption or DB repair."""
    if session is None:
        return "unavailable"
    try:
        inspection = await asyncio.wait_for(
            RuntimeService().inspect_session_record(session), timeout=3.0
        )
    except Exception:
        logger.warning("Runtime availability inspection failed", exc_info=True)
        return "unknown"
    if inspection.alive:
        if getattr(inspection, "details", {}).get("creation_provenance") == "unowned":
            return "unknown"
        return "available"
    return "unavailable"
