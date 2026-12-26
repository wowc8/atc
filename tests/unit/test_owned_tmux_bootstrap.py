"""Real isolated-socket ownership regression; no default-server cleanup."""

import asyncio
import os
import tempfile

from atc.runtime.tmux import bootstrap
from atc.runtime.tmux.substrate import run_tmux


def test_owned_bootstrap_closes_but_unowned_session_survives(monkeypatch):
    async def check():
        with tempfile.TemporaryDirectory(prefix="atc-owned-") as directory:
            monkeypatch.setenv("TMUX_TMPDIR", directory)
            monkeypatch.delenv("TMUX", raising=False)
            bootstrap._owned.clear()
            await bootstrap.create_bootstrap("owned")
            owner = bootstrap._owned[0]
            shell = int(owner.identity.split("|")[-1])
            await run_tmux("-S", owner.socket, "new-session", "-d", "-s", "unowned")
            try:
                await bootstrap.close_owned_bootstraps()
                assert (
                    await run_tmux("-S", owner.socket, "list-sessions", "-F", "#{session_name}")
                    == "unowned"
                )
                for _ in range(30):
                    try:
                        os.kill(shell, 0)
                    except ProcessLookupError:
                        break
                    await asyncio.sleep(0.05)
                else:
                    raise AssertionError("owned bootstrap shell survived")
            finally:
                # Exact disposable session created by THIS test, not a server kill.
                await run_tmux("-S", owner.socket, "kill-session", "-t", "unowned")

    asyncio.run(check())


def test_replaced_socket_never_issues_kill(monkeypatch, tmp_path):
    path = tmp_path / "socket"
    path.touch()
    info = path.stat()
    owner = bootstrap.Bootstrap(str(path), info.st_dev, info.st_ino + 1, "old", "$1")
    bootstrap._owned[:] = [owner]

    async def unexpected(*args):
        raise AssertionError(f"unowned socket contacted: {args}")

    monkeypatch.setattr(bootstrap, "run_tmux", unexpected)
    asyncio.run(bootstrap.close_owned_bootstraps())
    assert bootstrap._owned == [owner]
    bootstrap._owned.clear()


def test_changed_pane_inventory_never_issues_kill(monkeypatch, tmp_path):
    path = tmp_path / "socket"
    path.touch()
    info = path.stat()
    owner = bootstrap.Bootstrap(str(path), info.st_dev, info.st_ino, "original", "$1")
    bootstrap._owned[:] = [owner]
    calls = []

    async def changed(*args):
        calls.append(args)
        return "original\nadditional-pane"

    monkeypatch.setattr(bootstrap, "run_tmux", changed)
    asyncio.run(bootstrap.close_owned_bootstraps())
    assert len(calls) == 1 and "list-panes" in calls[0]
    bootstrap._owned.clear()
