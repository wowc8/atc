"""Release defaults must not silently convert saved provider identities."""

from pathlib import Path

import pytest

from atc.api.routers.projects import CreateProjectRequest
from atc.config import AgentProviderConfig, load_settings
from atc.state.models import Project


def test_fresh_release_defaults_to_codex(tmp_path: Path) -> None:
    assert AgentProviderConfig().default == "codex"
    assert load_settings(tmp_path).agent_provider.default == "codex"
    assert CreateProjectRequest(name="release").agent_provider == "codex"
    assert Project(id="release", name="Release", status="active").agent_provider == "codex"


@pytest.mark.parametrize("provider", ["claude_code", "opencode"])
def test_legacy_override_is_preserved_without_rewriting(
    tmp_path: Path, provider: str
) -> None:
    (tmp_path / "config.yaml").write_text("agent_provider:\n  default: codex\n")
    local = tmp_path / "config.local.yaml"
    saved = f"agent_provider:\n  default: {provider}\n  claude_command: legacy-claude\n"
    local.write_text(saved)
    settings = load_settings(tmp_path)
    assert settings.agent_provider.default == provider
    assert settings.agent_provider.claude_command == "legacy-claude"
    assert settings.token_tracker.codex_enabled is True
    assert local.read_text() == saved
