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

    def valid(self) -> bool:
        return all(
            type(v) is str and bool(v.strip()) for v in (self.session_id, self.provider)
        ) and all(v is None or (type(v) is str and bool(v.strip())) for v in (self.host, self.pane))


@dataclass(frozen=True, slots=True)
class QuiescenceRequest:
    instance_id: str
    generation: str
    nonce: str
    started_at: float
    deadline: float


@dataclass(frozen=True, slots=True)
class QuiescenceEvidence:
    identity: RetainedRuntime
    state: QuiescenceState
    request: QuiescenceRequest
    observed_at: float
    expires_at: float


async def inspect_retained_runtime(
    identity: RetainedRuntime, request: QuiescenceRequest
) -> QuiescenceEvidence:
    """Ask an optional provider inspect_quiescence(identity, request) capability.

    A provider must make a NEW authoritative observation after request.started_at,
    bind it to this request, and guarantee independent-input exclusion until
    expires_at (event-loop monotonic seconds, no later than request.deadline).
    Echoing a request onto cached observations violates this trusted-provider
    contract. Readiness/pane absence is never sufficient. No built-in provider
    currently implements this guarantee; unsupported providers remain unknown.
    """
    from atc.providers.registry import create_provider_runtime

    provider = create_provider_runtime(identity.provider)
    inspect = getattr(provider, "inspect_quiescence", None)
    if inspect is None:
        return QuiescenceEvidence(identity, QuiescenceState.UNKNOWN, request, 0.0, 0.0)
    return await inspect(identity, request)
