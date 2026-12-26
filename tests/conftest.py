"""Shared test fixtures: in-memory DB, mock tmux, test client."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from atc.api.app import create_app
from atc.config import Settings
from atc.core.home_ownership import HomeLease
from atc.state.db import ConnectionFactory
from atc.state.migrations import run_migrations

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture
def settings() -> Settings:
    """Test settings with in-memory database."""
    return Settings(database={"path": ":memory:"})


@pytest.fixture
def db_factory() -> ConnectionFactory:
    """In-memory ConnectionFactory with migrations applied."""
    factory = ConnectionFactory(":memory:")
    run_migrations(factory)
    return factory


@pytest.fixture
def backend_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Private ownership scope for factory-based transport tests."""
    home = tmp_path / "backend-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("ATC_HOME", str(home))
    yield home
    # Dependent app/client fixtures must release ownership before home teardown.
    # Reacquisition fails the test if an unstarted app leaked its descriptor.
    lease = HomeLease(home)
    lease.close()


@pytest.fixture
def app(settings: Settings, backend_home: Path) -> Iterator[TestClient]:
    """Transport-only client; no runtime resources have been started."""
    api = create_app(settings)
    client = TestClient(api)
    try:
        yield client
    finally:
        client.close()
        # No lifespan means no runtime/DB handles; the fixture owns this lease.
        api.state.home_lease.close()
