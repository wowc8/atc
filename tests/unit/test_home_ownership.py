"""Owned disposable homes only; no production runtime or agent processes."""

from __future__ import annotations

import os
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from atc.api import app as module
from atc.core.home_ownership import HomeLease, own_app


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ATC_HOME", str(tmp_path))
    monkeypatch.setenv("PYTHONPATH", str(Path("src").resolve()))


def test_subprocess_contention_and_crash_release(tmp_path):
    code = (
        "import os; from pathlib import Path; "
        "from atc.core.home_ownership import HomeLease; "
        "lease=HomeLease(Path(os.environ['ATC_HOME'])); print('owned',flush=True); input()"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=os.environ.copy(),
    )
    try:
        assert child.stdout.readline().strip() == "owned"
        with pytest.raises(BlockingIOError):
            HomeLease(tmp_path)
        child.kill()
        child.wait(timeout=5)
        lease = HomeLease(tmp_path)
        lease.close()
    finally:
        if child.poll() is None:
            child.kill()
        child.communicate(timeout=5)


def test_factory_duplicate_before_settings(tmp_path, monkeypatch):
    lease = HomeLease(tmp_path)
    settings = Mock(side_effect=AssertionError("must not load settings"))
    monkeypatch.setattr(module, "load_settings", settings)
    try:
        with pytest.raises(BlockingIOError):
            module.create_app()
        settings.assert_not_called()
    finally:
        lease.close()


def test_normal_factory_readiness_order_and_generation(tmp_path, monkeypatch):
    events = []

    @asynccontextmanager
    async def resources(app):
        events.append("open")
        yield
        with pytest.raises(BlockingIOError):
            HomeLease(tmp_path)
        events.append("closed")

    monkeypatch.setattr(module, "lifespan", resources)
    monkeypatch.setattr(module, "init_sentry", Mock())
    first = module.create_app()
    lease = first.state.home_lease
    query = {"instance_id": lease.instance_id, "generation": lease.generation}
    with TestClient(first) as client:
        assert client.get("/api/readiness").status_code == 503
        assert client.get("/api/readiness", params=query).status_code == 200
        assert (
            client.get("/api/readiness", params={**query, "generation": "stale"}).status_code == 503
        )
        with pytest.raises(BlockingIOError):
            module.create_app()
    assert events == ["open", "closed"]
    second = module.create_app()
    with TestClient(second) as client:
        assert second.state.home_lease.instance_id == lease.instance_id
        assert second.state.home_lease.generation != lease.generation
        assert client.get("/api/readiness", params=query).status_code == 503


def test_failed_shutdown_retains_ownership(tmp_path):
    @asynccontextmanager
    async def broken(app):
        yield
        raise RuntimeError("resource did not close")

    lease = HomeLease(tmp_path)
    app = own_app(FastAPI(lifespan=broken), lease, mode="normal")
    try:
        with pytest.raises(RuntimeError, match="did not close"), TestClient(app):
            pass
        assert not lease.ready
        with pytest.raises(BlockingIOError):
            HomeLease(tmp_path)
    finally:
        lease.close()


def test_aliases_share_lock(tmp_path):
    alias = tmp_path.parent / (tmp_path.name + "-alias")
    alias.symlink_to(tmp_path, target_is_directory=True)
    lease = HomeLease(tmp_path)
    try:
        with pytest.raises(BlockingIOError):
            HomeLease(alias)
    finally:
        lease.close()
        alias.unlink()
