"""Compatibility entrypoint for Leader runtime availability."""

from atc.runtime.availability import RuntimeAvailability as LeaderRuntimeStatus
from atc.runtime.availability import runtime_availability


async def leader_runtime_status(session: object | None) -> LeaderRuntimeStatus:
    return await runtime_availability(session)
