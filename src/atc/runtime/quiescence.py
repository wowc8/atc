"""Read-only, provider-neutral maintenance evidence; never readiness inference."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class QuiescenceState(StrEnum):
    UNKNOWN = "unknown"
    ACTIVE = "active"
    QUIESCENT = "quiescent"


@dataclass(frozen=True, slots=True)
class RetainedRuntime:
    session_id: str
    provider: str
    host: str | None
    pane: str | None


@dataclass(frozen=True, slots=True)
class QuiescenceEvidence:
    identity: RetainedRuntime
    state: QuiescenceState


async def inspect_retained_runtime(identity: RetainedRuntime) -> QuiescenceEvidence:
    """Ask the owning provider, never convert an idle prompt into quiescence.

    Providers may opt in with an async ``inspect_quiescence(identity)`` method.
    It must be read-only and prove no independent work can start for this exact
    identity while fenced. Existing terminal readiness does not prove that;
    unsupported providers deliberately remain unknown, including absent panes.
    """
    from atc.providers.registry import create_provider_runtime

    provider = create_provider_runtime(identity.provider)
    inspect = getattr(provider, "inspect_quiescence", None)
    if inspect is None:
        return QuiescenceEvidence(identity, QuiescenceState.UNKNOWN)
    return await inspect(identity)
