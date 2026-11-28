"""Reconnect replay is ordered, bounded, and explicit about unavailable history."""

from atc.terminal.history import TerminalHistory


def test_reconnect_replays_only_missing_output() -> None:
    history = TerminalHistory(limit=100)
    first = history.append("request\n")
    second = history.append("response\n" * 8)
    assert history.replay(history.epoch, first["end"]) == [second]
    assert history.replay(history.epoch, second["end"]) == []


def test_eviction_and_restart_require_new_snapshot() -> None:
    history = TerminalHistory(limit=10)
    first = history.append("old\n")
    history.append("new response\n")
    assert history.replay(history.epoch, first["end"]) is None
    assert history.replay("previous-backend", 0) is None
    assert history.replay(history.epoch, 999) is None
    assert history.retained_size <= 10
