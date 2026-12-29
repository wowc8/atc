"""Process-local proof for newly created, otherwise unused bootstrap sessions.

Never adopt existing sessions and never kill a server. Other sessions on the
same socket are outside this owner's authority.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from atc.runtime.tmux.substrate import run_tmux

_FORMAT = "#{socket_path}|#{pid}|#{session_id}|#{pane_id}|#{pane_pid}"


@dataclass(frozen=True)
class Bootstrap:
    socket: str
    device: int
    inode: int
    identity: str
    session: str


_owned: list[Bootstrap] = []


def has_owned_bootstraps() -> bool:
    """Conservative disclosure requirement only, never a process-exit claim."""
    return bool(_owned)


async def create_bootstrap(session_name: str) -> None:
    """Capture identities atomically from successful creation, never lookup/adopt."""
    identity = await run_tmux(
        "new-session",
        "-d",
        "-P",
        "-F",
        _FORMAT,
        "-s",
        session_name,
        "-x",
        "120",
        "-y",
        "40",
    )
    socket, _pid, session, _pane, _shell = identity.split("|")
    info = Path(socket).stat()
    _owned.append(Bootstrap(socket, info.st_dev, info.st_ino, identity, session))


async def close_owned_bootstraps() -> None:
    """Close only exact unchanged single-pane sessions this process created.

    Any new pane/window, replaced socket, or identity mismatch is retained.
    Errors propagate: failed finalization must not masquerade as successful Quit.
    """
    for owner in list(_owned):
        path = Path(owner.socket)
        if not path.exists():
            _owned.remove(owner)
            continue
        info = path.stat()
        if (info.st_dev, info.st_ino) != (owner.device, owner.inode):
            continue
        identity = await run_tmux(
            "-S",
            owner.socket,
            "list-panes",
            "-s",
            "-t",
            owner.session,
            "-F",
            _FORMAT,
        )
        if identity != owner.identity:
            continue
        await run_tmux("-S", owner.socket, "kill-session", "-t", owner.session)
        _owned.remove(owner)
