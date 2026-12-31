"""Disposable empty-runtime cross-home evidence for fresh-source recovery tests."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
from pathlib import Path

from atc.state.db import run_migrations


async def provision(root: Path, history: bool = False) -> tuple[Path, Path]:
    root.mkdir(mode=0o700, exist_ok=True)
    root.chmod(0o700)
    source, destination = root / "source", root / "destination"
    for home in (source, destination):
        home.mkdir(mode=0o700)
        (home / ".atc").mkdir(mode=0o700)
        await run_migrations(str(home / "atc.db"))
        with sqlite3.connect(home / "atc.db") as db:
            db.execute("PRAGMA journal_mode=DELETE")
        (root / (".atc-backend-" + home.name + ".lock")).touch(mode=0o600)
    receipt = {"home": str(destination), "agents_paused": True, "auto_resume": False}
    binding = {
        "source_home": str(source),
        "source_generation": 1,
        "operation_id": "operation",
        "transaction_id": "transaction",
        "destination": receipt,
    }
    (source / ".atc/restored-source-transaction.json").write_text(json.dumps(binding))
    checkpoint = {**binding, "state": "source_checkpointed"}
    (source / ".atc/restored-source-checkpoint.json").write_text(json.dumps(checkpoint))
    saved = source / (
        ".atc/native-history-1-2/native-checkpoint" if history else ".atc/native-checkpoint"
    )
    saved.mkdir(parents=True)
    database = (source / "atc.db").read_bytes()
    (saved / "database").write_bytes(database)
    manifest = {
        "home": str(source),
        "generation": 1,
        "purpose": "restore_activation",
        "entries": [
            {
                "name": "database",
                "source": str(source / "atc.db"),
                "bytes": len(database),
                "sha256": hashlib.sha256(database).hexdigest(),
            }
        ],
    }
    (saved / "complete.json").write_text(json.dumps(manifest))
    # Deliberately partial old routing/cleanup. Fresh recovery must not remove it.
    (source / ".atc/selected-home.json").write_text('{"partial":true}')
    (source / ".atc/maintenance-intent.cleanup-pending").write_text("retain")
    (destination / ".atc-staging-incomplete.json").write_text("retain")
    return source, destination


if __name__ == "__main__":
    import sys

    asyncio.run(provision(Path(sys.argv[1])))
