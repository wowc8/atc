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
    app = SimpleNamespace(state=SimpleNamespace(db=None))
    gate = Admission("12345678-1234-1234-1234-123456789abc", "abcdef12-1234-1234-1234-123456789abc")
    task = start(app, gate)
    assert task is not None
    await task


asyncio.run(main())
