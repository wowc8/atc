"""Disposable child: actual production channel + admission, no app/resources."""

import asyncio
import os
from types import SimpleNamespace

from atc.core.maintenance import Admission
from atc.core.owned_transport import start


async def main():
    if os.environ.get("FIXTURE_MODE") == "timeout":
        await asyncio.sleep(3)
        return
    if os.environ.get("FIXTURE_MODE") == "checkpoint":
        import tempfile
        from pathlib import Path

        import aiosqlite

        from atc.core.home_ownership import HomeLease

        with tempfile.TemporaryDirectory(prefix="atc-checkpoint-") as directory:
            home = Path(directory)
            lease = HomeLease(home)
            try:
                async with aiosqlite.connect(home / "state.db") as db:
                    await db.execute("CREATE TABLE sessions(status, id, provider, host, tmux_pane)")
                    await db.execute("CREATE TABLE payload(value)")
                    await db.execute("INSERT INTO payload VALUES ('retained')")
                    await db.commit()
                    app = SimpleNamespace(state=SimpleNamespace(db=db, home_lease=lease))
                    gate = Admission(lease.instance_id, lease.generation)
                    await start(app, gate)
                    assert lease.fd >= 0
                    assert (home / ".atc" / f"database-checkpoint-{lease.generation}.sqlite3").is_file()
                    try:
                        HomeLease(home)
                    except BlockingIOError:
                        pass
                    else:
                        raise AssertionError("canonical lease escaped")
            finally:
                lease.close()
        return
    app = SimpleNamespace(state=SimpleNamespace(db=None))
    gate = Admission("12345678-1234-1234-1234-123456789abc", "abcdef12-1234-1234-1234-123456789abc")
    task = start(app, gate)
    assert task is not None
    await task


asyncio.run(main())
