#!/usr/bin/env python3
"""Opt-in benign signed artifact/filegraph fixture, NOT native updater acceptance.

Uses existing authorized custody and pinned Tauri signer; never generates keys.
All mutable fixture files live beneath a fresh TemporaryDirectory. No app launches.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import tarfile
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

VERSION = "0.0.0-signed-fixture"
ROOT = Path(__file__).resolve().parents[1]


def run(custody: Path, output: Path) -> None:
    custody = custody.resolve(strict=True)
    for name, mode in [("", 0o700), ("updater.key", 0o600), ("password", 0o600),
                       ("updater.key.pub", 0o600)]:
        p = custody / name
        assert not p.is_symlink() and p.stat().st_uid == os.getuid()
        assert stat.S_IMODE(p.stat().st_mode) == mode
    verifier = ROOT / "scripts/signed_fixture_verifier/target/debug/atc-signed-fixture-verifier"
    subprocess.run(["cargo", "build", "--locked", "--offline", "--manifest-path",
                    str(ROOT / "scripts/signed_fixture_verifier/Cargo.toml"),
                    "--target-dir", str(verifier.parents[1])], check=True)
    results: dict[str, object] = {"production_gate": False,
                                 "native_installed_app_acceptance": False}
    with tempfile.TemporaryDirectory(prefix="atc-signed-fixture-") as directory:
        home = Path(directory)
        source = home / "source"
        source.mkdir()
        (source / "fixture.txt").write_text("ATC benign updater artifact fixture; not an application.\n")
        artifact = home / "fixture.tar.gz"
        with tarfile.open(artifact, "w:gz") as archive:
            archive.add(source / "fixture.txt", arcname="fixture.txt")
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("TAURI_SIGNING_", "TAURI_PRIVATE_"))}
        env["TAURI_SIGNING_PRIVATE_KEY_PATH"] = str(custody / "updater.key")
        env["TAURI_SIGNING_PRIVATE_KEY_PASSWORD"] = (custody / "password").read_text()
        signed = subprocess.run([str(custody / "tooling/node_modules/.bin/tauri"),
                                 "signer", "sign", "--app-version", VERSION, str(artifact)],
                                env=env, capture_output=True, timeout=120)
        del env["TAURI_SIGNING_PRIVATE_KEY_PASSWORD"]
        if signed.returncode:
            raise RuntimeError("Authorized signer failed; output suppressed")
        signature = Path(str(artifact) + ".sig")
        public = custody / "updater.key.pub"
        installed = home / "installed"
        installed.mkdir()
        (installed / "fixture.txt").write_text("original disposable installation\n")
        baseline = (installed / "fixture.txt").read_bytes()

        def verify(payload: Path, sig: Path, key: Path | str = public,
                   version: str = VERSION) -> bool:
            return subprocess.run([str(verifier), str(payload), str(sig), str(key), version],
                                  capture_output=True, timeout=15).returncode == 0

        assert verify(artifact, signature)
        results["authorized_signature"] = "PASS"
        damaged = home / "damaged.tar.gz"
        damaged.write_bytes(artifact.read_bytes() + b"altered")
        malformed = home / "malformed.sig"
        malformed.write_text("invalid signature")
        for name, payload, sig, key, version in [
            ("tampered_payload", damaged, signature, public, VERSION),
            ("invalid_signature", artifact, malformed, public, VERSION),
            ("missing_signature", artifact, home / "missing.sig", public, VERSION),
            ("wrong_key", artifact, signature, "--upstream-wrong-key", VERSION),
            ("wrong_version", artifact, signature, public, "0.0.0-other"),
        ]:
            assert not verify(payload, sig, key, version)
            assert (installed / "fixture.txt").read_bytes() == baseline
            results[name] = "PASS: rejected; disposable installation unchanged"

        data = artifact.read_bytes()

        class Interrupted(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data[:len(data) // 2])
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_RDWR)
                self.connection.close()

            def log_message(self, *_args: object) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), Interrupted)
        worker = threading.Thread(target=server.handle_request, daemon=True)
        worker.start()
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            connection.request("GET", "/fixture")
            try:
                connection.getresponse().read()
            except http.client.IncompleteRead:
                results["network_interruption"] = "PASS: truncated HTTP body rejected"
            else:
                raise AssertionError("truncated body accepted")
        finally:
            connection.close()
            worker.join(timeout=5)
            server.server_close()
        assert (installed / "fixture.txt").read_bytes() == baseline
        checkpoint = home / "checkpoint"
        shutil.copytree(installed, checkpoint)
        # Filegraph seam only: this deliberately does not call Update::install.
        assert verify(artifact, signature)
        with tarfile.open(artifact) as archive:
            archive.extractall(installed, filter="data")
        assert (installed / "fixture.txt").read_bytes() == (source / "fixture.txt").read_bytes()
        results["verified_filegraph_install"] = "PASS (not native platform install)"
        shutil.rmtree(installed)
        shutil.copytree(checkpoint, installed)
        assert (installed / "fixture.txt").read_bytes() == baseline
        results["filegraph_rollback"] = "PASS (not Lifecycle/NativeAdapter rollback)"
    results["temporary_home_removed"] = not home.exists()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--custody", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    run(args.custody, args.output)
