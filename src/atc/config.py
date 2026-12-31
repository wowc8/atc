"""Pydantic settings loader — reads config.yaml + config.local.yaml overrides."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings


class ServerConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8420
    reload: bool = False


class DatabaseConfig(BaseModel):
    path: str = "atc.db"
    wal_mode: bool = True


class TowerConfig(BaseModel):
    enabled: bool = True
    auto_start: bool = False
    max_concurrent_aces: int = 5


class ResourceMonitorConfig(BaseModel):
    enabled: bool = True
    interval_seconds: int = 5
    # Maximum concurrent Aces across all projects (absolute ceiling)
    max_concurrent_aces: int = 3
    # CPU % threshold above which ace spawning is throttled
    cpu_throttle_threshold: float = 70.0
    # RAM % threshold above which ace spawning is throttled
    ram_throttle_threshold: float = 75.0
    # CPU % threshold above which no new aces are spawned
    cpu_pause_threshold: float = 85.0
    # RAM % threshold above which no new aces are spawned
    ram_pause_threshold: float = 90.0


class GitHubConfig(BaseModel):
    poll_interval_seconds: int = 60


class TokenTrackerConfig(BaseModel):
    poll_interval_seconds: int = 30
    codex_enabled: bool = True
    codex_sessions_glob: str = "~/.codex/sessions/**/*.jsonl"


class HeartbeatConfig(BaseModel):
    enabled: bool = True
    interval_seconds: int = 30
    check_interval_seconds: int = 60
    stale_threshold_seconds: int = 120


class LoggingConfig(BaseModel):
    level: str = "INFO"


class SentryConfig(BaseModel):
    """Sentry crash reporting configuration (opt-in)."""

    enabled: bool = False
    dsn: str = ""
    traces_sample_rate: float = 0.0
    environment: str = "development"


class QALoopConfig(BaseModel):
    enabled: bool = True
    poll_interval_seconds: int = 30
    max_iterations: int = 5
    task_poll_interval_seconds: int = 10
    test_timeout_seconds: int = 300
    task_wait_timeout_seconds: int = 3600


class AgentProviderConfig(BaseModel):
    """Configuration for the agent provider abstraction layer."""

    default: str = "codex"
    opencode_url: str = "http://localhost:4096"
    opencode_username: str | None = None
    opencode_password: str | None = None
    tmux_session: str = "atc"
    claude_command: str = "claude"
    codex_command: str = "codex"
    plugin_dirs: list[str] = []


class BackupConfig(BaseModel):
    """Configuration for the backup subsystem."""

    auto_backup_enabled: bool = True
    auto_backup_interval_hours: int = 24
    local_backup_dir: str = "~/Documents/ATC Backups"
    keep_last_n: int = 7
    # Dropbox
    dropbox_enabled: bool = False
    dropbox_app_key: str = ""
    dropbox_app_secret: str = ""
    dropbox_refresh_token: str | None = None
    # Google Drive
    gdrive_enabled: bool = False
    gdrive_client_id: str = ""
    gdrive_client_secret: str = ""
    gdrive_credentials: dict[str, Any] | None = None
    gdrive_folder_id: str | None = None


class Settings(BaseSettings):
    server: ServerConfig = ServerConfig()
    database: DatabaseConfig = DatabaseConfig()
    tower: TowerConfig = TowerConfig()
    resource_monitor: ResourceMonitorConfig = ResourceMonitorConfig()
    github: GitHubConfig = GitHubConfig()
    token_tracker: TokenTrackerConfig = TokenTrackerConfig()
    heartbeat: HeartbeatConfig = HeartbeatConfig()
    logging: LoggingConfig = LoggingConfig()
    sentry: SentryConfig = SentryConfig()
    agent_provider: AgentProviderConfig = AgentProviderConfig()
    qa_loop: QALoopConfig = QALoopConfig()
    backup: BackupConfig = BackupConfig()
    # Dedicated Anthropic API key for agent sessions (real sk-ant-* key).
    # Falls back to ANTHROPIC_API_KEY when not set.
    atc_api_key: str | None = Field(default=None, validation_alias="ATC_ANTHROPIC_API_KEY")


def _load_yaml(path: Path) -> dict[str, Any]:
    if path.exists():
        with open(path) as f:
            return yaml.safe_load(f) or {}
    return {}


def load_settings(
    config_dir: Path | None = None, *, local_policy: dict[str, Any] | None = None
) -> Settings:
    """Load ordinary YAML or an already validated restored local policy.

    A bound policy replaces YAML inputs entirely, including an empty policy.
    Desktop endpoint overrides apply equally to both paths.
    """
    base_dir = config_dir or Path.cwd()
    base = _load_yaml(base_dir / "config.yaml") if local_policy is None else local_policy
    local = _load_yaml(base_dir / "config.local.yaml") if local_policy is None else {}

    # Merge local overrides into base (shallow per top-level key)
    for key, value in local.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            base[key].update(value)
        else:
            base[key] = value

    # Legacy budget configuration is accepted only for upgrade compatibility.
    # It is no longer exposed or used; token_tracker remains independent.
    base.pop("budget", None)
    # Removed UI-only controls had no runtime consumers. Ignore old local keys
    # without changing native provider subagents, helper audit, or token tracking.
    base.pop("provider_helpers", None)
    # Desktop freezes this public loopback endpoint for every owned generation.
    port = os.environ.get("ATC_SERVER_PORT")
    if port is not None:
        if not port or not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
            raise ValueError("invalid_ATC_SERVER_PORT")
        base.setdefault("server", {}).update(host="127.0.0.1", port=int(port))
    return Settings(**base)
