"""All server starters share the recovery gate; synthetic homes only."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from atc.api import app as app_module
from atc.backup import review
from atc.config import Settings


@pytest.fixture
def homes(tmp_path, monkeypatch):
    native = tmp_path / "native"
    runtime = tmp_path / "runtime"
    native.mkdir()
    runtime.mkdir()
    monkeypatch.setenv("HOME", str(native))
    monkeypatch.setenv("ATC_HOME", str(runtime))
    monkeypatch.setenv("TMUX_TMPDIR", str(tmp_path / "tmux"))
    monkeypatch.chdir(runtime)
    return native, runtime


def start(kind):
    if kind == "factory":
        app_module.create_app()
    elif kind == "explicit-settings":
        app_module.create_app(Settings())
    elif kind == "console":
        app_module.main()
    elif kind == "module":
        runpy.run_module("atc", run_name="__main__")
    else:
        runpy.run_module("atc.server_main", run_name="__main__")


@pytest.mark.parametrize(
    "starter", ["factory", "explicit-settings", "console", "module", "sidecar"]
)
@pytest.mark.parametrize("location", [0, 1])
@pytest.mark.parametrize("name", ["maintenance-intent.json", "maintenance-intent.cleanup-pending"])
@pytest.mark.parametrize("entry", ["empty", "corrupt", "directory", "dangling", "intent"])
def test_every_starter_refuses_before_settings_or_resources(
    homes, monkeypatch, starter, location, name, entry
):
    marker = homes[location] / ".atc" / name
    marker.parent.mkdir()
    if entry == "directory":
        marker.mkdir()
    elif entry == "dangling":
        marker.symlink_to(marker.parent / "absent")
    else:
        marker.write_bytes({"empty": b"", "corrupt": b"{", "intent": b'{"phase":"intent"}'}[entry])
    before = marker.lstat()
    forbidden = Mock(side_effect=AssertionError("pre-gate effect"))
    for name in (
        "load_settings",
        "init_sentry",
        "run_migrations",
        "EventBus",
        "WsHub",
        "PtyStreamPool",
    ):
        monkeypatch.setattr(app_module, name, forbidden)
    monkeypatch.setattr("uvicorn.run", forbidden)
    monkeypatch.setattr("socket.socket", forbidden)
    monkeypatch.setattr("subprocess.Popen", forbidden)
    # Inherited native transport identity is not authority to ignore crash state.
    monkeypatch.setenv("ATC_MAINTENANCE_OWNER", "1")
    monkeypatch.setenv("ATC_MAINTENANCE_SOCKET", "/synthetic/not-connected")
    with pytest.raises(ValueError, match="maintenance_recovery_required"):
        start(starter)
    forbidden.assert_not_called()
    assert marker.lstat() == before
    assert not (homes[1] / "atc.db").exists()


def test_cwd_cannot_bypass_native_intent(homes, monkeypatch):
    monkeypatch.delenv("ATC_HOME")
    marker = homes[0] / ".atc" / "maintenance-intent.json"
    marker.parent.mkdir()
    marker.touch()
    with pytest.raises(ValueError, match="maintenance_recovery_required"):
        review.review_home()


@pytest.mark.parametrize("location", [0, 1])
@pytest.mark.parametrize("name", ["maintenance-intent.json", "maintenance-intent.cleanup-pending"])
def test_uncertain_io_fails_closed(homes, monkeypatch, location, name):
    original = Path.lstat

    def denied(path):
        if path == homes[location] / ".atc" / name:
            raise PermissionError("synthetic denial")
        return original(path)

    monkeypatch.setattr(Path, "lstat", denied)
    with pytest.raises(ValueError, match="maintenance_recovery_required"):
        review.review_home()


@pytest.mark.parametrize("location", [0, 1])
@pytest.mark.parametrize("fault", ["dangling", "io"])
def test_uncertain_parent_fails_closed(homes, monkeypatch, location, fault):
    parent = homes[location] / ".atc"
    if fault == "dangling":
        parent.symlink_to(homes[location] / "absent")
    else:
        original = Path.lstat

        def denied(path):
            if path == parent:
                raise PermissionError("synthetic parent denial")
            return original(path)

        monkeypatch.setattr(Path, "lstat", denied)
    with pytest.raises(ValueError, match="maintenance_recovery_required"):
        review.review_home()


def test_absent_marker_ordinary_startup_and_native_bootstrap(homes, monkeypatch):
    monkeypatch.setenv("ATC_MAINTENANCE_OWNER", "1")
    monkeypatch.setenv("ATC_MAINTENANCE_SOCKET", "/synthetic/not-connected")
    assert review.review_home() is None
    settings = Settings()
    load = Mock(return_value=settings)
    monkeypatch.setattr(app_module, "load_settings", load)
    monkeypatch.setattr(app_module, "init_sentry", Mock())
    app = app_module.create_app()
    try:
        expected = settings.model_copy(deep=True)
        expected.database.path = str(homes[1] / "atc.db")
        assert app.state.settings == expected
        assert settings.database.path == "atc.db"
        assert "/api/health" in app.openapi()["paths"]
        load.assert_called_once_with(homes[1])
    finally:
        # Construction-only fixture: no lifespan resources were started.
        app.state.home_lease.close()


def test_sidecar_normal_dispatch_preserves_gate_and_owned_main(homes, monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "argv", ["atc-backend"])
    original = review.review_home

    def checked_review(**kwargs):
        calls.append("review")
        return original(**kwargs)

    def checked_settings(home):
        calls.append("settings")
        raise RuntimeError("construction-only stop")

    monkeypatch.setattr(review, "review_home", checked_review)
    monkeypatch.setattr(app_module, "load_settings", checked_settings)
    with pytest.raises(RuntimeError, match="construction-only stop"):
        runpy.run_module("atc.server_main", run_name="__main__")
    assert calls == ["review", "review", "settings"]


def test_sidecar_worker_dispatch_remains_restricted(homes, monkeypatch):
    from atc.core import paused_candidate

    # A maintenance worker is not an alternate normal-server starter.
    marker = homes[0] / ".atc" / "maintenance-intent.json"
    marker.parent.mkdir()
    marker.touch()
    before = marker.lstat()
    args = ["atc-backend", "--maintenance-review-worker", "review-home", "3", "4", "{}"]
    monkeypatch.setattr(sys, "argv", args)
    calls = []
    monkeypatch.setattr(paused_candidate, "main", lambda: calls.append(list(sys.argv)))
    forbidden = Mock(side_effect=AssertionError("normal startup in worker"))
    monkeypatch.setattr(review, "review_home", forbidden)
    monkeypatch.setattr(app_module, "main", forbidden)
    runpy.run_module("atc.server_main", run_name="__main__")
    assert calls == [["atc-backend", "review-home", "3", "4", "{}"]]
    forbidden.assert_not_called()
    assert marker.lstat() == before
