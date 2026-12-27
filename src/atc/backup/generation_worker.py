"""Offline native-selected worker; no settings, router or runtime construction."""

from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

from atc.backup.restored_generation import materialize_generation
from atc.backup.staging import _json


def run(args: list[str]) -> None:
    """Return the durable materialization receipt only through inherited IPC."""
    if len(args) != 3:
        raise ValueError("Invalid generation worker arguments")
    home, transaction, descriptor = args
    # Duplicate, so embedding callers keep ownership of their descriptor.
    with socket.socket(fileno=os.dup(int(descriptor))) as channel:
        if channel.family != socket.AF_UNIX or channel.type != socket.SOCK_STREAM:
            raise ValueError("Private generation channel required")
        channel.settimeout(2)
        receipt = materialize_generation(Path(home), transaction)
        encoded = _json(receipt)
        if len(encoded) > 65536:
            raise ValueError("Generation receipt too large")
        channel.sendall(encoded)


def main() -> None:
    run(sys.argv[1:])


if __name__ == "__main__":
    main()
