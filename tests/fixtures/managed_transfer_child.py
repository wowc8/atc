"""Disposable real managed server for native-controller acceptance."""

import os
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite
from fastapi import FastAPI

from atc.core.home_ownership import HomeLease, own_app
from atc.core.maintenance_lifecycle import install
from atc.core.maintenance_shutdown import run

home = Path(os.environ["ATC_HOME"])
mode = os.environ.get("FIXTURE_MODE", "normal")


@asynccontextmanager
async def resources(app):
    async with aiosqlite.connect(home / ("atc.db" if mode == "transaction" else "state.db")) as db:
        if mode != "transaction":
            await db.execute("CREATE TABLE sessions(status,id,provider,host,tmux_pane)")
            # Strict shutdown needs both retained-runtime inventories, even empty.
            await db.execute("CREATE TABLE provider_helper_runs(status)")
        if mode != "transaction":
            await db.execute("CREATE TABLE payload(value)")
            await db.execute("INSERT INTO payload VALUES ('retained')")
        await db.commit()
        app.state.db = db
        yield
    (home / "closed").write_text("closed")
    if mode == "finalizer-failure":
        raise RuntimeError("injected finalizer failure")


app = own_app(install(FastAPI(lifespan=resources)), HomeLease(home), mode="normal")
if mode != "transaction":
    (home / ".atc").mkdir()
    (home / ".atc/maintenance-intent.json").write_text("{}")
if mode == "wrong-inode":
    import atc.core.maintenance_shutdown as shutdown

    original_prepare = shutdown.prepare

    async def wrong_inode(*args):
        response = await original_prepare(*args)
        response["lock_inode"] += 1
        return response

    shutdown.prepare = wrong_inode
if mode == "missing-descriptor":
    import atc.core.maintenance_shutdown as shutdown

    def missing(app, lease):
        app.state.maintenance_handoff.sendall(b"L")
        app.state.maintenance_handoff.close()

    shutdown.complete = missing
run(app, host="127.0.0.1", port=0, log_level="critical")
