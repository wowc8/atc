"""Disposable, fully consented review input for the native destination test."""
import asyncio
import json
import sys
from pathlib import Path
from uuid import uuid4

from atc.backup.activation import activation_plan, prepare_activation
from atc.backup.portable import approval_document, restore_approved
from atc.backup.service import BackupService
from atc.state.db import run_migrations


async def main():
    source = Path(sys.argv[1])
    await run_migrations(str(source / "atc.db"))
    config = source / "config.yaml"
    config.write_text("server:\n  host: 127.0.0.1\n  port: 0\n")
    archive = (await BackupService(source / "atc.db", config, backup_dir=source / "backups").create()).path
    parent = source / ".atc-restore-homes"
    parent.mkdir(mode=0o700)
    operation = str(uuid4())
    staged = restore_approved(archive, parent / ("review-" + operation), approval_document(archive, {"projects": {}, "roots": [], "root_mappings": []}))
    prepared = prepare_activation(staged, activation_plan(staged))
    print(json.dumps({"operation": operation, "transaction": prepared["transaction_id"]}))


asyncio.run(main())
