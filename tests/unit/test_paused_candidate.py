"""Disposable real review children; canonical lock and persistent refusal."""

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from atc.core.home_ownership import HomeLease
from atc.state.db import run_migrations


@pytest.mark.parametrize("mode", ["normal", "wrong-generation", "corrupt-marker", "crash"])
async def test_real_paused_candidate(tmp_path, mode):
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
    marker = tmp_path / ".atc-review.json"
    marker.write_text("{" if mode == "corrupt-marker" else json.dumps(review))
    expected = {
        "protocol_version": 1,
        "native_generation": 9 if mode == "wrong-generation" else 8,
        "review": review,
    }
    parent, child_socket = socket.socketpair()
    parent.settimeout(3)
    child = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "atc.core.paused_candidate",
            str(tmp_path),
            str(lease.fd),
            str(child_socket.fileno()),
            json.dumps(expected),
        ],
        pass_fds=(lease.fd, child_socket.fileno()),
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    child_socket.close()
    try:
        if mode in ("corrupt-marker", "wrong-generation"):
            assert parent.recv(4096) == b""
            assert child.wait(timeout=3) != 0
        else:
            actual = json.loads(parent.recv(4096))
            capability = actual.pop("http_capability")
            assert len(capability) == 64
            port = actual["http_port"]
            assert actual == {
                **expected,
                "http_port": port,
                "ready": True,
                "admission_fenced": True,
                "agents_paused": True,
                "recovery_review": True,
            }
            import httpx

            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                assert client.get("/api/review").status_code == 401
                client.headers.update(
                    {
                        "Authorization": "Bearer " + capability,
                        "X-ATC-Instance": review["instance_id"],
                        "X-ATC-Generation": review["generation"],
                    }
                )
                assert (
                    client.get("/api/review", headers={"Host": "evil.invalid"}).status_code == 403
                )
                assert client.get("/api/review", headers={"Origin": "null"}).status_code == 403
                assert (
                    client.get(
                        "/api/review", headers={"Origin": "https://evil.invalid"}
                    ).status_code
                    == 403
                )
                assert (
                    client.get("/api/review", headers={"X-ATC-Generation": "foreign"}).status_code
                    == 401
                )
                assert (
                    client.get("/api/review", headers={"X-ATC-Instance": "foreign"}).status_code
                    == 401
                )
                assert (
                    client.get(
                        "/api/review", headers={"Authorization": "Bearer foreign"}
                    ).status_code
                    == 401
                )
                desktop = client.get("/api/review", headers={"Origin": "tauri://localhost"})
                assert desktop.status_code == 200
                assert desktop.headers["access-control-allow-origin"] == "tauri://localhost"
                assert (
                    client.options(
                        "/api/review",
                        headers={
                            "Origin": "tauri://localhost",
                            "Access-Control-Request-Method": "GET",
                            "Access-Control-Request-Headers": (
                                "authorization,x-atc-instance,x-atc-generation"
                            ),
                        },
                    ).status_code
                    == 204
                )
                health = client.get("/api/health").json()
                assert health["instance_id"] == review["instance_id"]
                assert health["generation"] == review["generation"]
                assert health["runtime_enabled"] is False
                assert client.get("/api/review").status_code == 200
                assert client.post("/api/projects").status_code == 403
                assert client.get("/api/projects").status_code == 403
            with pytest.raises(BlockingIOError):
                HomeLease(tmp_path)
            if mode == "crash":
                child.kill()
                assert child.wait(timeout=3) != 0
            else:
                parent.sendall(b"stop\n")
                assert parent.recv(4096) == b"stopped\n"
                assert child.wait(timeout=3) == 0
                with (
                    httpx.Client(trust_env=False) as stopped_client,
                    pytest.raises(httpx.ConnectError),
                ):
                    stopped_client.get(f"http://127.0.0.1:{port}/api/review", timeout=1)
        assert marker.exists()
        lease.close()
        # Even after all process descriptors close, unresolved recovery refuses.
        with pytest.raises(ValueError, match="maintenance_intent_unresolved"):
            HomeLease(tmp_path)
    finally:
        if child.poll() is None:
            child.kill()
        child.communicate(timeout=3)
        parent.close()
        lease.close()
