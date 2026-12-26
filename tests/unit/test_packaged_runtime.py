"""Frozen executable acceptance: no source path is supplied to the child."""

import asyncio
import json
import os
import signal
import socket
import subprocess
import time

import httpx
import psutil
import pytest

from atc.core.home_ownership import HomeLease
from atc.state.db import run_migrations

BINARY = os.environ.get("ATC_TEST_SIDECAR")
pytestmark = pytest.mark.skipif(
    not BINARY, reason="set ATC_TEST_SIDECAR to actual PyInstaller artifact"
)


def child_env(home):
    return {
        "HOME": str(home),
        "ATC_HOME": str(home),
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "TMPDIR": "/tmp",
        "TMUX_TMPDIR": os.environ["ATC_TEST_TMUX_TMPDIR"],
    }


def test_frozen_normal_start_stop(tmp_path):
    # Config selects an isolated port; cwd=/ reproduces desktop startup.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    (tmp_path / ".atc").mkdir()
    (tmp_path / "config.yaml").write_text(f"server:\n  host: 127.0.0.1\n  port: {port}\n")
    log = (tmp_path / "normal.log").open("w+")
    child = subprocess.Popen([BINARY], cwd="/", env=child_env(tmp_path), stdout=log, stderr=log)
    try:
        with httpx.Client(trust_env=False) as client:
            for _ in range(240):
                assert child.poll() is None, log.read()
                try:
                    response = client.get(f"http://127.0.0.1:{port}/api/health", timeout=0.2)
                    if response.status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.1)
            else:
                pytest.fail("normal sidecar health timeout")
        workers = psutil.Process(child.pid).children(recursive=True)
        assert workers, "expected the actual PyInstaller one-file worker"
        child.send_signal(signal.SIGTERM)
        # Uvicorn re-raises SIGTERM after awaited lifespan shutdown; the
        # PyInstaller parent propagates that expected signal exit status.
        assert child.wait(timeout=15) in (0, -signal.SIGTERM)
        _, alive = psutil.wait_procs(workers, timeout=5)
        assert not alive, f"surviving PyInstaller workers: {alive}"
        (tmp_path / "result.json").write_text(
            json.dumps(
                {
                    "mode": "normal",
                    "pid": child.pid,
                    "workers": [p.pid for p in workers],
                    "port": port,
                    "health_status": response.status_code,
                    "exit": child.returncode,
                    "surviving_workers": [],
                }
            )
        )
        log.seek(0)
        assert "Application shutdown complete." in log.read()
        with httpx.Client(trust_env=False) as client, pytest.raises(httpx.ConnectError):
            client.get(f"http://127.0.0.1:{port}/api/health", timeout=1)
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=5)
        log.close()


async def test_frozen_worker_inherited_fds_authenticated_http(tmp_path):
    await run_migrations(str(tmp_path / "atc.db"))
    lease = HomeLease(tmp_path)
    (tmp_path / ".atc").mkdir()
    (tmp_path / ".atc/maintenance-intent.json").write_text("{}")
    review = {
        "version": 1,
        "mode": "review",
        "instance_id": lease.instance_id,
        "generation": "00000000-0000-4000-8000-000000000008",
    }
    (tmp_path / ".atc-review.json").write_text(json.dumps(review))
    parent, channel = socket.socketpair()
    parent.settimeout(30)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(16)
    port = listener.getsockname()[1]
    expected = {"protocol_version": 1, "native_generation": 8, "review": review, "http_port": port}
    child = subprocess.Popen(
        [
            BINARY,
            "--maintenance-review-worker",
            str(tmp_path),
            str(lease.fd),
            str(channel.fileno()),
            json.dumps(expected),
            str(listener.fileno()),
        ],
        pass_fds=(lease.fd, channel.fileno(), listener.fileno()),
        cwd="/",
        env=child_env(tmp_path),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    channel.close()
    listener.close()
    try:
        ready = json.loads(await asyncio.to_thread(parent.recv, 8192))
        assert ready["ready"] and ready["http_port"] == port
        workers = psutil.Process(child.pid).children(recursive=True)
        assert workers, "expected the actual PyInstaller one-file worker"
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
            assert client.get("/api/review").status_code == 401
            client.headers.update(
                {
                    "Authorization": "Bearer " + ready["http_capability"],
                    "X-ATC-Instance": review["instance_id"],
                    "X-ATC-Generation": review["generation"],
                }
            )
            assert client.get("/api/review").status_code == 200
            assert (
                client.get(
                    "/api/review", headers={"Authorization": "Bearer not-the-private-capability"}
                ).status_code
                == 401
            )
            assert (
                client.get(
                    "/api/review", headers={"X-ATC-Generation": "stale-generation"}
                ).status_code
                == 401
            )
            assert client.get("/api/health").json()["runtime_enabled"] is False
            assert client.post("/api/projects").status_code == 403
        parent.sendall(b"stop\n")
        assert await asyncio.to_thread(parent.recv, 8192) == b"stopped\n"
        assert child.wait(timeout=15) == 0
        _, alive = psutil.wait_procs(workers, timeout=5)
        assert not alive, f"surviving PyInstaller workers: {alive}"
        assert json.loads((tmp_path / ".atc-review.json").read_text()) == review
        assert (tmp_path / ".atc/maintenance-intent.json").is_file()
        (tmp_path / "result.json").write_text(
            json.dumps(
                {
                    "mode": "maintenance",
                    "pid": child.pid,
                    "workers": [p.pid for p in workers],
                    "port": port,
                    "unauthenticated": 401,
                    "authenticated": 200,
                    "mutation": 403,
                    "runtime_enabled": False,
                    "exit": child.returncode,
                    "surviving_workers": [],
                    "review_marker_retained": True,
                }
            )
        )
        with httpx.Client(trust_env=False) as client, pytest.raises(httpx.ConnectError):
            client.get(f"http://127.0.0.1:{port}/api/review", timeout=1)
    finally:
        if child.poll() is None:
            child.kill()
        out, err = child.communicate(timeout=5)
        (tmp_path / "worker.stdout.log").write_bytes(out)
        (tmp_path / "worker.stderr.log").write_bytes(err)
        parent.close()
        lease.close()
    assert child.returncode == 0, (out, err)
