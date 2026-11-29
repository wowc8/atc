"""Removed helper controls must not affect runtime or telemetry configuration."""

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from atc.api.routers.settings import router
from atc.config import load_settings


@pytest.mark.parametrize("method", ["get", "put"])
def test_helper_settings_endpoint_removed(method: str) -> None:
    app = FastAPI()
    app.include_router(router, prefix="/api/settings")
    with TestClient(app) as client:
        assert client.request(method, "/api/settings/provider-helpers").status_code == 404
    assert "/api/settings/provider-helpers" not in app.openapi()["paths"]


def test_legacy_helper_yaml_ignored_without_changing_runtime_or_tokens(tmp_path: Path) -> None:
    (tmp_path / "config.yaml").write_text(
        "agent_provider:\n  default: codex\n  codex_command: /custom/codex\n"
        "token_tracker:\n  codex_enabled: true\n  poll_interval_seconds: 17\n"
        "provider_helpers:\n  enabled: false\n  audit_enabled: false\n"
    )
    local = tmp_path / "config.local.yaml"
    legacy = "provider_helpers:\n  default_visibility: full\n"
    local.write_text(legacy)
    settings = load_settings(tmp_path)
    assert "provider_helpers" not in settings.model_dump()
    assert settings.agent_provider.default == "codex"
    assert settings.agent_provider.codex_command == "/custom/codex"
    assert settings.token_tracker.codex_enabled is True
    assert settings.token_tracker.poll_interval_seconds == 17
    assert local.read_text() == legacy


def test_fresh_settings_have_no_helper_controls(tmp_path: Path) -> None:
    settings = load_settings(tmp_path)
    assert "provider_helpers" not in settings.model_dump()
    assert settings.agent_provider.default == "codex"
    assert settings.token_tracker.codex_enabled is True
