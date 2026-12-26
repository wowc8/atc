"""Bounded drain contract: synthetic evidence only, no running agents."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from atc.core.maintenance import Admission
from atc.runtime.quiescence import QuiescenceEvidence, QuiescenceState, RetainedRuntime


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "state,expected", [("unknown", "unknown"), ("active", "active"), ("quiescent", "idle")]
)
async def test_retained_identity_requires_exact_authoritative_evidence(state, expected):
    identity = RetainedRuntime("s", "test", None, "%1")
    checker = AsyncMock(return_value=QuiescenceEvidence(identity, QuiescenceState(state)))
    gate = Admission("i", "g", quiescence_check=checker)
    gate.fence("i", "g")
    cursor = AsyncMock()
    cursor.fetchall.return_value = [("idle", "%1")]
    inventory = AsyncMock()
    inventory.fetchall.return_value = [("s", "test", None, "%1")]
    db = SimpleNamespace(execute=AsyncMock(side_effect=[cursor, inventory]))
    result = await gate.drain(db)
    assert result["work"] == expected
    assert result["activation_allowed"] is False
    assert result["agents_paused"] is False
    checker.assert_awaited_once_with(identity)


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["timeout", "mismatch", "exception", "malformed"])
async def test_failures_remain_unknown(failure):
    async def check(identity):
        if failure == "timeout":
            await asyncio.Event().wait()
        if failure == "exception":
            raise RuntimeError("provider unavailable")
        if failure == "malformed":
            return True
        return QuiescenceEvidence(
            RetainedRuntime("other", "test", None, "%1"), QuiescenceState.QUIESCENT
        )

    gate = Admission("i", "g", quiescence_check=check)
    gate.fence("i", "g")
    cursor = AsyncMock()
    cursor.fetchall.return_value = [("idle", "%1")]
    inventory = AsyncMock()
    inventory.fetchall.return_value = [("s", "test", None, "%1")]
    db = SimpleNamespace(execute=AsyncMock(side_effect=[cursor, inventory]))
    assert (await asyncio.wait_for(gate.drain(db), 1))["work"] == "unknown"


@pytest.mark.asyncio
async def test_unsupported_provider_is_unknown(monkeypatch):
    from atc.providers import registry
    from atc.runtime.quiescence import inspect_retained_runtime

    monkeypatch.setattr(registry, "create_provider_runtime", lambda name: object())
    identity = RetainedRuntime("s", "test", None, "%1")
    assert (await inspect_retained_runtime(identity)).state is QuiescenceState.UNKNOWN
