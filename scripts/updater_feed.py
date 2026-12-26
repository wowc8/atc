#!/usr/bin/env python3
"""Verify native updater assets and assemble/promote public Tauri v2 feeds.

Uses the established minisign verifier; never loads a private key. Publication is
an explicit separate gate, not a side effect of generating a candidate manifest.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from prepare_release import TAG, release_metadata

ROOT = Path(__file__).resolve().parents[1]
FEED_ROOT = "https://raw.githubusercontent.com/wowc8/atc/updater-feed"


def channel(tag: str) -> str:
    return "prerelease" if release_metadata(tag)[1] else "stable"


def endpoint(name: str) -> str:
    if name not in ("stable", "prerelease"):
        raise ValueError("Unknown updater channel")
    return f"{FEED_ROOT}/{name}.json"


def version_key(version: str) -> tuple:
    release_metadata("v" + version)
    match = TAG.fullmatch("v" + version)
    assert match
    pre = match.group(4)
    identifiers = (
        tuple((0, int(p)) if p.isdigit() else (1, p) for p in pre.split(".")) if pre else ()
    )
    return (int(match[1]), int(match[2]), int(match[3]), pre is None, identifiers)


def asset_names(version: str) -> dict[str, str]:
    release_metadata("v" + version)
    # Explicit tauri-action assetNamePattern, including native architecture.
    return {
        "darwin-aarch64": f"ATC_{version}_darwin_aarch64.app.tar.gz",
        "darwin-x86_64": f"ATC_{version}_darwin_x64.app.tar.gz",
        "linux-x86_64": f"ATC_{version}_linux_amd64.AppImage",
    }


def signature_bytes(signature: str) -> bytes:
    try:
        decoded = base64.b64decode(signature, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("Invalid updater signature encoding") from None
    if not decoded:
        raise ValueError("Empty updater signature")
    return decoded


def verify_payload(payload: Path, signature: str, version: str | None = None) -> None:
    if not payload.is_file() or payload.stat().st_size == 0:
        raise ValueError("Missing or empty updater payload")
    config = json.loads((ROOT / "src-tauri/tauri.conf.json").read_text())
    public = base64.b64decode(config["plugins"]["updater"]["pubkey"], validate=True)
    with tempfile.TemporaryDirectory(prefix="atc-public-verify-") as directory:
        key = Path(directory) / "public.key"
        sig = Path(directory) / "payload.minisig"
        key.write_bytes(public)
        sig.write_bytes(signature_bytes(signature))
        try:
            subprocess.run(
                ["minisign", "-Vm", str(payload), "-p", str(key), "-x", str(sig)],
                check=True,
                capture_output=True,
                timeout=120,
            )
        except (subprocess.SubprocessError, OSError):
            raise RuntimeError("Updater signature rejected (verifier output withheld)") from None
    if version is not None:
        lines = signature_bytes(signature).decode("utf-8").splitlines()
        comments = [
            line.removeprefix("trusted comment: ")
            for line in lines
            if line.startswith("trusted comment: ")
        ]
        versions = [
            field.removeprefix("version:")
            for comment in comments
            for field in comment.split("\t")
            if field.startswith("version:")
        ]
        if versions != [version]:
            raise ValueError("Updater signature does not bind the exact release version")


def build_manifest(tag: str, assets: Path, published: str, notes: str) -> dict:
    version, _ = release_metadata(tag)
    if datetime.fromisoformat(published.replace("Z", "+00:00")).utcoffset() is None:
        raise ValueError("Publication time must include timezone")
    platforms = {}
    for platform, name in asset_names(version).items():
        payload = assets / name
        signature = assets / (name + ".sig")
        if not payload.is_file() or not signature.is_file():
            raise ValueError("Incomplete updater artifact/signature matrix")
        boxed = signature.read_text().strip()
        signature_bytes(boxed)
        verify_payload(payload, boxed, version)
        platforms[platform] = {
            "url": (
                f"https://github.com/wowc8/atc/releases/download/{quote(tag, safe='')}/"
                f"{quote(name, safe='')}"
            ),
            "signature": boxed,
        }
    return {"version": version, "notes": notes, "pub_date": published, "platforms": platforms}


def advance_channels(manifest: dict, directory: Path) -> list[str]:
    version = manifest["version"]
    candidate = version_key(version)
    channels = (
        ["prerelease"] if channel("v" + version) == "prerelease" else ["stable", "prerelease"]
    )
    changed = []
    directory.mkdir(parents=True, exist_ok=True)
    for name in channels:
        destination = directory / f"{name}.json"
        if (
            destination.exists()
            and version_key(json.loads(destination.read_text())["version"]) >= candidate
        ):
            continue
        destination.write_text(json.dumps(manifest, indent=2) + "\n")
        changed.append(name)
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument(
        "--release",
        type=Path,
        required=True,
        help="gh release view --json tagName,publishedAt,body,isDraft,isPrerelease",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--channels", type=Path, help="Explicit publication only; release must already be public"
    )
    args = parser.parse_args()
    metadata = json.loads(args.release.read_text())
    if metadata["tagName"] != args.tag or metadata["isPrerelease"] != release_metadata(args.tag)[1]:
        raise ValueError("Release metadata differs from validated tag/channel")
    if args.channels and (metadata["isDraft"] or not metadata["publishedAt"]):
        raise ValueError("Draft releases cannot enter public updater feeds")
    # Draft candidate timestamp is not a claim of publication; regenerated on promotion.
    published = metadata["publishedAt"] or "1970-01-01T00:00:00Z"
    manifest = build_manifest(args.tag, args.assets, published, metadata["body"] or "")
    args.output.write_text(json.dumps(manifest, indent=2) + "\n")
    if args.channels:
        advance_channels(manifest, args.channels)


if __name__ == "__main__":
    main()
