"""Codex tmux creation provenance; no OS process or descendant ownership."""

from __future__ import annotations

from dataclasses import dataclass

from atc.runtime.errors import RuntimeInvocationError

CREATION_FORMAT = (
    "#{socket_path}|#{pid}|#{start_time}|#{session_id}|#{session_created}|"
    "#{pane_id}|#{pane_pid}|#{pane_dead}"
)


@dataclass(frozen=True)
class CodexCreationIdentity:
    socket: str
    server_pid: str
    server_started: str
    session: str
    session_created: str
    pane: str
    pane_pid: str
    pane_dead: str

    @classmethod
    def parse(cls, response: str) -> CodexCreationIdentity:
        fields = response.split("|")
        if (
            len(fields) != 8
            or not fields[0].startswith("/")
            or not all(fields[i].isdigit() and int(fields[i]) > 0 for i in (1, 2, 4, 6))
            or not fields[3].startswith("$")
            or not fields[3][1:].isdigit()
            or not fields[5].startswith("%")
            or not fields[5][1:].isdigit()
            or fields[7] != "0"
        ):
            raise RuntimeInvocationError("codex_creation_identity_unavailable")
        return cls(*fields)
