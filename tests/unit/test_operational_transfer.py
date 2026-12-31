"""Disposable real Uvicorn + SQLite + canonical flock transfer."""

import array
import json
import os
import socket
import subprocess
import sys

import pytest

from atc.core.home_ownership import HomeLease

CHILD = """
import os
from pathlib import Path
from contextlib import asynccontextmanager
import aiosqlite
from fastapi import FastAPI
from atc.core.home_ownership import HomeLease, own_app
from atc.core.maintenance_lifecycle import install
from atc.core.maintenance_shutdown import run
home = Path(os.environ['ATC_HOME'])
@asynccontextmanager
async def resources(app):
    async with aiosqlite.connect(home / 'state.db') as db:
        await db.execute('CREATE TABLE sessions(status,id,provider,host,tmux_pane)')
        await db.execute(
            'CREATE TABLE provider_helper_runs(id,provider,helper_id,parent_session_id,status)'
        )
        await db.execute('CREATE TABLE payload(value)')
        await db.execute("INSERT INTO payload VALUES ('retained')")
        await db.commit()
        app.state.db = db
        yield
    (home / 'closed').write_text('closed')
    if os.environ.get('FAIL_CLOSE'):
        raise RuntimeError('injected closure failure')
app = own_app(install(FastAPI(lifespan=resources)), HomeLease(home), mode='normal')
(home / '.atc').mkdir()
(home / '.atc' / 'maintenance-intent.json').write_text('{}')
run(app, host='127.0.0.1', port=0, log_level='critical')
"""


@pytest.mark.parametrize("crash", [False, True])
def test_real_server_db_transfer(tmp_path, crash):
    # Keep rendezvous short for Darwin sockaddr_un.
    import tempfile

    with tempfile.TemporaryDirectory(prefix="atc-ipc-", dir="/tmp") as directory:
        os.chmod(directory, 0o700)
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(directory + "/ipc")
        listener.listen()
        listener.settimeout(8)
        env = {
            **os.environ,
            "ATC_HOME": str(tmp_path),
            "ATC_MAINTENANCE_SOCKET": directory + "/ipc",
            "ATC_MAINTENANCE_OWNER": "7",
        }
        if crash:
            env["FAIL_CLOSE"] = "1"
        child = subprocess.Popen([sys.executable, "-c", CHILD], env=env)
        received = -1
        try:
            peer, _ = listener.accept()
            peer.settimeout(8)
            with peer:
                stream = peer.makefile("rb", buffering=0)
                identity = None

                def request(operation):
                    peer.sendall(
                        json.dumps(
                            dict(
                                protocol_version=1, owner=7, operation=operation, identity=identity
                            )
                        ).encode()
                        + b"\n"
                    )
                    return json.loads(stream.readline())

                discovered = request("identity")
                identity = [discovered["instance_id"], discovered["generation"]]
                assert request("fence")["work"] == "idle"
                assert request("checkpoint_database")["checkpoint_kind"] == "database_only"
                with pytest.raises(BlockingIOError):
                    HomeLease(tmp_path)
                assert request("shutdown")["shutdown_requested"]
                data, ancillary, flags, _ = peer.recvmsg(1, socket.CMSG_SPACE(4))
                child.wait(timeout=8)
                assert (tmp_path / "closed").read_text() == "closed"
                if crash:
                    assert data == b"" and not ancillary
                    # Process death released flock, but durable intent STILL blocks.
                    with pytest.raises(ValueError, match="maintenance_intent_unresolved"):
                        HomeLease(tmp_path)
                else:
                    assert data == b"L" and not flags
                    fds = array.array("i")
                    fds.frombytes(ancillary[0][2])
                    received = fds[0]
                    with pytest.raises(BlockingIOError):
                        HomeLease(tmp_path)
                    import sqlite3

                    checkpoint = tmp_path / (
                        f".atc/database-checkpoint-{discovered['generation']}.sqlite3"
                    )
                    with sqlite3.connect(checkpoint) as db:
                        assert db.execute("SELECT value FROM payload").fetchone() == ("retained",)
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=8)
            if received >= 0:
                os.close(received)
            listener.close()
