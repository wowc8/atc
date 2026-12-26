"""Synthetic production lifecycle boundary; never starts providers or real homes."""
import asyncio
from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI

from atc.core import maintenance, owned_transport
from atc.core.maintenance_lifecycle import install


@pytest.mark.asyncio
async def test_shared_gate_before_resources_and_awaited_channel_cleanup(monkeypatch):
    events = []

    @asynccontextmanager
    async def resources(app):
        assert maintenance.active is app.state.maintenance
        events.append("resources-start")
        yield
        events.append("resources-stop")

    async def channel():
        try:
            await asyncio.Event().wait()
        finally:
            events.append("channel-stop")

    def start(app, gate):
        assert gate is maintenance.active
        events.append("channel-start")
        return asyncio.create_task(channel())

    monkeypatch.setattr(owned_transport, "start", start)
    app = install(FastAPI(lifespan=resources))
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0)
        gate = app.state.maintenance
        gate.fence(gate.instance_id, gate.generation)
        with pytest.raises(maintenance.MaintenanceRefused), gate.enter():
            pass
    assert events == ["resources-start", "channel-start", "channel-stop", "resources-stop"]
    assert maintenance.active is None
    assert gate.fenced


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure", ["startup", "cancel", "channel-start", "channel-stop", "resources-stop"]
)
async def test_failed_lifecycle_retains_fenced_exact_owner(monkeypatch, failure):
    events = []
    waiting = asyncio.Event()
    started = asyncio.Event()
    background = None
    channel_task = None
    effects = []

    @maintenance.runtime_admission
    async def operation():
        effects.append("effect")

    async def survivor():
        started.set()
        await waiting.wait()
        await operation()

    @asynccontextmanager
    async def resources(app):
        nonlocal background
        background = asyncio.create_task(survivor())
        await started.wait()
        if failure == "startup":
            raise RuntimeError("injected-startup")
        if failure == "cancel":
            await asyncio.Event().wait()
        try:
            yield
        finally:
            assert app.state.maintenance.fenced
            events.append("resources-stop")
            if failure == "resources-stop":
                raise RuntimeError("injected-resources-stop")

    async def channel():
        try:
            await asyncio.Event().wait()
        finally:
            events.append("channel-stop")
            if failure == "channel-stop":
                raise RuntimeError("injected-channel-stop")

    def start(app, gate):
        nonlocal channel_task
        if failure == "channel-start":
            raise RuntimeError("injected-channel-start")
        channel_task = asyncio.create_task(channel())
        return channel_task

    monkeypatch.setattr(owned_transport, "start", start)
    assert maintenance.active is None
    app = install(FastAPI(lifespan=resources))
    gate = app.state.maintenance

    async def run():
        async with app.router.lifespan_context(app):
            await asyncio.sleep(0)

    lifecycle = asyncio.create_task(run())
    try:
        if failure == "cancel":
            await started.wait()
            lifecycle.cancel()
            with pytest.raises(asyncio.CancelledError):
                await lifecycle
        else:
            with pytest.raises(RuntimeError, match=f"injected-{failure}"):
                await lifecycle
        assert maintenance.active is gate
        assert gate.fenced
        with pytest.raises(maintenance.MaintenanceRefused):
            await operation()
        waiting.set()
        with pytest.raises(maintenance.MaintenanceRefused):
            await background
        assert effects == []
        second = install(FastAPI())
        with pytest.raises(RuntimeError, match="already owns"):
            async with second.router.lifespan_context(second):
                pytest.fail("failed owner replaced")
        assert maintenance.active is gate
        if channel_task is not None:
            assert channel_task.done()
            assert events == ["channel-stop", "resources-stop"]
        elif failure == "channel-start":
            assert events == ["resources-stop"]
    finally:
        # Synthetic owners only: prove all disposable tasks closed before reset.
        for task in (lifecycle, background, channel_task):
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        monkeypatch.setattr(maintenance, "active", None)


@pytest.mark.asyncio
async def test_fresh_generation_and_no_duplicate_wrapper():
    first = install(FastAPI())
    second = install(FastAPI())
    assert first.state.maintenance.generation != second.state.maintenance.generation
    with pytest.raises(RuntimeError, match="already_installed"):
        install(first)
    async with first.router.lifespan_context(first):
        with pytest.raises(RuntimeError, match="already owns"):
            async with second.router.lifespan_context(second):
                pass
    assert maintenance.active is None
