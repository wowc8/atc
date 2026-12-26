#!/usr/bin/env python3
"""Gate the actual macOS updater tarball, separately from installer trust.

Runs only on an isolated CI runner; signature verified before private extraction.
Reuses the existing Apple trust gates instead of inventing another signing path.
"""

from __future__ import annotations

import argparse
import json
import plistlib
import tarfile
import tempfile
from pathlib import Path

from release_build import checked_output, verify_app
from updater_feed import ROOT, verify_payload


def verify_macos_payload(target: str) -> None:
    arches = {"aarch64-apple-darwin": "arm64", "x86_64-apple-darwin": "x86_64"}
    if target not in arches:
        raise ValueError("Unsupported macOS updater target")
    version = json.loads((ROOT / ".generated-release-config.json").read_text())["version"]
    payload = ROOT / "src-tauri/target" / target / "release/bundle/macos/ATC.app.tar.gz"
    signature = Path(str(payload) + ".sig").read_text().strip()
    verify_payload(payload, signature, version)
    with tempfile.TemporaryDirectory(prefix="atc-updater-trust-") as directory:
        with tarfile.open(payload, "r:gz") as archive:
            # Python 3.12+ data filter rejects paths/links escaping the private root.
            archive.extractall(directory, filter="data")
        app = Path(directory) / "ATC.app"
        if set(Path(directory).iterdir()) != {app}:
            raise ValueError("Updater must contain exactly ATC.app")
        info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
        if info.get("CFBundleShortVersionString") != version:
            raise ValueError("Updater app version differs from release tag")
        verify_app(app)
        for binary in (info["CFBundleExecutable"], "atc-server"):
            checked_output(
                ["lipo", str(app / "Contents/MacOS" / binary), "-verify_arch", arches[target]]
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True)
    verify_macos_payload(parser.parse_args().target)
