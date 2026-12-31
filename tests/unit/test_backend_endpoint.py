"""Public desktop route never changes private owner transport authority."""
import pytest

from atc.config import load_settings


def test_explicit_port_overrides_restored_config(tmp_path, monkeypatch):
    (tmp_path / "config.yaml").write_text("server:\n  host: 0.0.0.0\n  port: 8420\n")
    monkeypatch.setenv("ATC_SERVER_PORT", "18427")
    settings = load_settings(tmp_path)
    assert (settings.server.host, settings.server.port) == ("127.0.0.1", 18427)


@pytest.mark.parametrize("port", ["", "0", "65536", "-1", "+8420", " 8420", "8420\n", "https://example.com"])
def test_invalid_selection_fails_closed(tmp_path, monkeypatch, port):
    monkeypatch.setenv("ATC_SERVER_PORT", port)
    with pytest.raises(ValueError, match="invalid_ATC_SERVER_PORT"):
        load_settings(tmp_path)


def test_absent_selection_keeps_default(tmp_path, monkeypatch):
    monkeypatch.delenv("ATC_SERVER_PORT", raising=False)
    assert load_settings(tmp_path).server.port == 8420
