"""Private native-selected review child. No normal runtime or provider startup."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import stat
import sys
from pathlib import Path

from atc.backup.review import _create_review_app, _marker


async def serve(home: Path, lease_fd: int, channel_fd: int, expected: dict[str, object]) -> None:
    home = home.resolve(strict=True)
    from atc.core.home_lock import lock_path

    lock = lock_path(home)
    info = os.fstat(lease_fd)
    canonical = lock.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or (info.st_dev, info.st_ino) != (canonical.st_dev, canonical.st_ino)
    ):
        raise ValueError("candidate_lease_invalid")
    staged = expected.get("staged_review") is True
    if not staged and not (home / ".atc/maintenance-intent.json").is_file():
        raise ValueError("candidate_intent_missing")
    native = expected.get("native_generation")
    review = expected.get("review")
    if (
        type(native) is not int
        or not 0 < native <= 0xFFFFFFFFFFFF
        or not isinstance(review, dict)
        or (not staged and review.get("generation") != f"00000000-0000-4000-8000-{native:012x}")
    ):
        raise ValueError("candidate_generation_mismatch")
    if _marker(home) != review:
        raise ValueError("candidate_marker_mismatch")
    app = _create_review_app(home)
    # The existing review lifespan performs exact-schema, immutable inventory;
    # no normal application factory/settings/migrations/services are constructed.
    with socket.socket(fileno=channel_fd) as channel:
        channel.settimeout(2)
        import uvicorn

        # Native owns the bound listener and transfers it, never discovers a port.
        listener = (
            socket.socket(fileno=int(sys.argv[5]))
            if len(sys.argv) > 5
            else socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        )
        if len(sys.argv) <= 5:
            listener.bind(("127.0.0.1", 0))
            listener.listen(16)
        if listener.getsockname()[0] != "127.0.0.1":
            raise ValueError("candidate_listener_invalid")
        port = listener.getsockname()[1]
        if expected.get("http_port", port) != port:
            raise ValueError("candidate_listener_mismatch")
        from atc.core.review_http_boundary import ReviewHTTPBoundary

        boundary = ReviewHTTPBoundary(app, port, review["instance_id"], review["generation"])
        server = uvicorn.Server(uvicorn.Config(boundary, log_level="warning", access_log=False))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            while not server.started:
                if task.done():
                    await task
                    raise ValueError("candidate_http_not_started")
                await asyncio.sleep(0.005)
            if _marker(home) != review:
                raise ValueError("candidate_marker_changed")
            ready = {
                **expected,
                "ready": True,
                "http_port": port,
                "http_capability": boundary.capability,
                "admission_fenced": True,
                "agents_paused": True,
                "recovery_review": True,
            }
            channel.sendall(json.dumps(ready).encode() + b"\n")
            # EOF/crash never clears the persistent marker or intent.
            channel.settimeout(None)
            request = await asyncio.to_thread(channel.recv, 4096)
            if request != b"stop\n":
                raise ValueError("candidate_stop_invalid")
        finally:
            boundary.revoke()
            server.should_exit = True
            await task
            listener.close()
        channel.sendall(b"stopped\n")
    os.close(lease_fd)


def main() -> None:
    asyncio.run(
        serve(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), json.loads(sys.argv[4]))
    )


if __name__ == "__main__":
    main()
