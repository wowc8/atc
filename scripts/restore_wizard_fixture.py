"""Disposable real-router browser fixture; no normal ATC lifespan or user data.

PYTHONPATH=src python scripts/restore_wizard_fixture.py --port 8497 --evidence /tmp/evidence
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

import uvicorn
from fastapi import FastAPI

import atc
from atc.api.routers.backup import router
from atc.backup.service import BackupService
from atc.state.db import run_migrations


async def provision(home: Path) -> Path:
    db = home / "source" / "atc.db"
    db.parent.mkdir()
    await run_migrations(str(db))
    with closing(sqlite3.connect(db)) as conn, conn:
        for pid, repo in [("p", "/old/repo"), ("q", None)]:
            conn.execute(
                "INSERT INTO projects(id,name,repo_path,created_at,updated_at) "
                "VALUES(?,?,?,'now','now')",
                (pid, "Recovery fixture " + pid, repo),
            )
        conn.execute(
            "INSERT INTO context_entries(id,scope,project_id,key,entry_type,value,"
            "created_at,updated_at) VALUES('c','project','p','notes','path',"
            "'\"/old/repo/notes.md\"','now','now')"
        )
        conn.execute(
            "INSERT INTO sessions(id,project_id,session_type,name,status,host,tmux_session,"
            "tmux_pane,auto_accept,created_at,updated_at) "
            "VALUES('s','p','ace','Synthetic Ace','working','old-host',"
            "'old-tmux','%9',1,'now','now')"
        )
    return (
        await BackupService(db, home / "absent.yaml", backup_dir=home / "archives").create()
    ).path


def snapshot(home: Path) -> dict[str, str]:
    return {
        str(p.relative_to(home)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in home.rglob("*")
        if p.is_file()
    }


def main() -> None:
    assert Path(atc.__file__).resolve() == (
        Path(__file__).resolve().parents[1] / "src" / "atc" / "__init__.py"
    ), "Fixture must import this worktree's source via explicit PYTHONPATH"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    if args.port == 8420 or not 1024 <= args.port <= 65535:
        parser.error("Use an isolated unprivileged port, not 8420")
    args.evidence.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="atc-wizard-browser-") as directory:
        home = Path(directory).resolve()
        os.environ["HOME"] = str(home)
        os.environ["ATC_HOME"] = str(home)
        archive = asyncio.run(provision(home))
        before = snapshot(home)
        report = {
            "home": str(home),
            "archive": str(archive),
            "cwd": os.getcwd(),
            "python": sys.executable,
            "python_version": sys.version,
            "atc_import": atc.__file__,
            "guard_calls": [],
            "source_before": before,
        }
        (args.evidence / "fixture.json").write_text(json.dumps(report, indent=2))

        def guard(event: str, arguments: object) -> None:
            if event in {"subprocess.Popen", "os.system", "os.posix_spawn", "os.fork", "os.exec"}:
                report["guard_calls"].append(event)
                raise AssertionError("Runtime launch forbidden in recovery browser fixture")

        sys.addaudithook(guard)
        app = FastAPI()
        app.include_router(router, prefix="/api/backup")
        try:
            uvicorn.run(app, host="127.0.0.1", port=args.port)
        finally:
            after = {
                k: v for k, v in snapshot(home).items() if not k.startswith(".atc-restore-homes/")
            }
            report["source_after"] = after
            report["source_unchanged"] = before == after
            report["temporary_home_removed_on_exit"] = True
            (args.evidence / "fixture-final.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
