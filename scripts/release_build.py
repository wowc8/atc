#!/usr/bin/env python3
"""Tauri action build hook: macOS must pass trust checks before asset upload."""

from __future__ import annotations

import base64
import binascii
import contextlib
import json
import os
import plistlib
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = "Developer ID Application: MATTHEW MADISON COLE (EU5WH62X97)"
TEAM = "EU5WH62X97"
REQUIRED = (
    "APPLE_CERTIFICATE",
    "APPLE_CERTIFICATE_PASSWORD",
    "APPLE_API_ISSUER",
    "APPLE_API_KEY",
    "APPLE_API_KEY_BASE64",
)


def temporary_root(env: Mapping[str, str]) -> Path:
    runner = Path(env["RUNNER_TEMP"])
    if not runner.is_absolute():
        raise RuntimeError("RUNNER_TEMP must be absolute")
    return runner / "atc-notarization"


def cleanup(env: Mapping[str, str]) -> None:
    root = temporary_root(env)
    if root.exists():
        shutil.rmtree(root)


@contextlib.contextmanager
def signing_environment(env: Mapping[str, str]) -> Iterator[dict[str, str]]:
    missing = [name for name in REQUIRED if not env.get(name, "").strip()]
    if missing:
        raise RuntimeError("Missing macOS release credentials: " + ", ".join(missing))
    try:
        key_bytes = base64.b64decode("".join(env["APPLE_API_KEY_BASE64"].split()), validate=True)
    except (binascii.Error, ValueError):
        raise RuntimeError("Invalid APPLE_API_KEY_BASE64") from None
    if not key_bytes:
        raise RuntimeError("Empty APPLE_API_KEY_BASE64")
    root = temporary_root(env)
    root.mkdir(mode=0o700, exist_ok=True)
    root.chmod(0o700)
    with tempfile.TemporaryDirectory(prefix="key-", dir=root) as directory:
        key = Path(directory).resolve() / "AuthKey.p8"
        fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(key_bytes)
        child = dict(env)
        # Force the reviewed identity and API-key mode; never inherit ad-hoc/Apple-ID overrides.
        for name in ("APPLE_ID", "APPLE_PASSWORD", "APPLE_TEAM_ID", "APPLE_API_KEY_BASE64"):
            child.pop(name, None)
        child["APPLE_SIGNING_IDENTITY"] = IDENTITY
        child["APPLE_API_KEY_PATH"] = str(key)
        yield child


def checked_output(args: list[str]) -> str:
    try:
        result = subprocess.run(args, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as error:
        # Never echo arbitrary tool output: it can include credentials or CI control
        # sequences. Translate recognized diagnostics to fixed, safe reason labels.
        output = ((error.stdout or "") + (error.stderr or "")).lower()
        reasons = {
            "no such file": "artifact missing",
            "code object is not signed at all": "unsigned code object",
            "invalid signature": "invalid signature",
            "a sealed resource is missing or invalid": "invalid sealed resource",
            "rejected": "assessment rejected",
            "ticket not found": "notarization ticket missing",
            "resource busy": "resource busy",
        }
        reason = next(
            (label for text, label in reasons.items() if text in output),
            "tool rejected artifact (output withheld)",
        )
        # Call sites supply only fixed operations and artifact paths, never secrets.
        operation = " ".join(args)
        raise RuntimeError(
            f"Trust verification failed: {operation!r}; exit={error.returncode}; {reason}"
        ) from None
    return result.stdout + result.stderr


def verify_signature(path: Path, *, runtime: bool = False) -> None:
    checked_output(["codesign", "--verify", "--deep", "--strict", "--verbose=2", str(path)])
    signature = checked_output(["codesign", "--display", "--verbose=4", str(path)])
    lines = signature.splitlines()
    if f"Authority={IDENTITY}" not in lines or f"TeamIdentifier={TEAM}" not in lines:
        raise RuntimeError("Expected ATC Developer ID signature: " + str(path))
    if runtime and "(runtime)" not in signature:
        raise RuntimeError("Missing hardened runtime: " + str(path))


def verify_app(app: Path) -> None:
    verify_signature(app, runtime=True)
    binaries = app / "Contents/MacOS"
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    main_binary = info.get("CFBundleExecutable")
    if not isinstance(main_binary, str) or Path(main_binary).name != main_binary:
        raise RuntimeError("Invalid app CFBundleExecutable")
    for name in (main_binary, "atc-server"):
        binary = binaries / name
        if not binary.is_file():
            raise RuntimeError("Missing bundled executable: " + name)
        verify_signature(binary, runtime=True)
        output = checked_output(
            [
                "codesign",
                "--display",
                "--entitlements",
                "-",
                "--xml",
                str(binary),
            ]
        )
        start = output.find("<?xml")
        if start < 0:
            start = output.find("<plist")
        end = output.find("</plist>")
        if start < 0 or end < 0:
            raise RuntimeError("Missing runtime entitlements: " + name)
        entitlements = plistlib.loads(output[start : end + len("</plist>")].encode())
        if entitlements != {"com.apple.security.cs.disable-library-validation": True}:
            raise RuntimeError("Unexpected runtime entitlements: " + name)
    checked_output(["xcrun", "stapler", "validate", str(app)])
    checked_output(["spctl", "--assess", "--type", "execute", "--verbose=4", str(app)])


def notarize_dmg(dmg: Path, env: Mapping[str, str]) -> None:
    """Submit the final signed container, then staple before any upload discovery."""
    verify_signature(dmg)
    # Do not use checked_output: authentication arguments must never enter errors.
    try:
        result = subprocess.run(
            [
                "xcrun",
                "notarytool",
                "submit",
                str(dmg),
                "--key",
                env["APPLE_API_KEY_PATH"],
                "--key-id",
                env["APPLE_API_KEY"],
                "--issuer",
                env["APPLE_API_ISSUER"],
                "--wait",
                "--timeout",
                "20m",
                "--output-format",
                "json",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=1260,
        )
    except (subprocess.SubprocessError, OSError):
        raise RuntimeError("Final DMG notarization failed (tool output withheld)") from None
    try:
        response = json.loads(result.stdout)
    except (ValueError, TypeError):
        raise RuntimeError("Final DMG notarization returned invalid JSON") from None
    if not isinstance(response, dict) or response.get("status") != "Accepted":
        raise RuntimeError("Final DMG notarization was not Accepted")
    checked_output(["xcrun", "stapler", "staple", str(dmg)])


def release_dmg(args: list[str]) -> Path:
    try:
        target = args[args.index("--target") + 1]
    except (ValueError, IndexError):
        raise RuntimeError("macOS release requires explicit native --target") from None
    if target not in ("aarch64-apple-darwin", "x86_64-apple-darwin"):
        raise RuntimeError("Unsupported macOS release target")
    bundle = ROOT / "src-tauri/target" / target / "release/bundle"
    # With --bundles dmg, bundler 2.11.1 removes the intermediate macos/ATC.app.
    # The signed installer and its contained app are the distribution trust boundary.
    dmgs = list((bundle / "dmg").glob("*.dmg"))
    if len(dmgs) != 1:
        raise RuntimeError("Expected exactly one release DMG")
    return dmgs[0]


def verify_artifacts(args: list[str], env: Mapping[str, str]) -> None:
    dmg = release_dmg(args)
    bundle = dmg.parent.parent
    verify_signature(dmg)
    checked_output(["xcrun", "stapler", "validate", str(dmg)])
    checked_output(
        [
            "spctl",
            "--assess",
            "--type",
            "open",
            "--context",
            "context:primary-signature",
            "--verbose=4",
            str(dmg),
        ]
    )
    standalone = bundle / "macos/ATC.app"
    if standalone.exists():
        # Also gate a separately retained app when app,dmg are requested together.
        verify_app(standalone)
    # Tauri staples the app before packaging; independently gate both trust boundaries.
    directory = tempfile.mkdtemp(prefix="atc-dmg-", dir=env["RUNNER_TEMP"])
    try:
        mounted = False
        try:
            checked_output(
                [
                    "hdiutil",
                    "attach",
                    "-readonly",
                    "-nobrowse",
                    "-mountpoint",
                    directory,
                    str(dmg),
                ]
            )
            mounted = True
            verify_app(Path(directory) / "ATC.app")
        finally:
            if mounted or os.path.ismount(directory):
                primary = sys.exception()
                try:
                    checked_output(["hdiutil", "detach", directory])
                except RuntimeError:
                    # A busy filesystem must not leave a verified/rejected image mounted.
                    try:
                        checked_output(["hdiutil", "detach", "-force", directory])
                    except RuntimeError as detach_error:
                        if isinstance(primary, RuntimeError):
                            raise RuntimeError(
                                f"{primary}; cleanup failed: {detach_error}"
                            ) from None
                        raise
    finally:
        # Never recursively clean a mountpoint if the OS refuses detachment.
        # rmdir only removes the empty host directory after a successful detach.
        if not os.path.ismount(directory):
            Path(directory).rmdir()


def main(args: list[str]) -> None:
    if args == ["--cleanup"]:
        cleanup(os.environ)
        return
    command = ["cargo", "tauri", *args]
    if sys.platform != "darwin" or args == ["--version"]:
        subprocess.run(command, check=True)
        return
    if not args or args[0] != "build":
        raise RuntimeError("Release hook only supports build or --version")
    if "--no-sign" in args or "--no-bundle" in args:
        raise RuntimeError("Unsigned/unbundled release builds are forbidden")
    version = checked_output(["cargo", "tauri", "--version"]).strip()
    if version != "tauri-cli 2.13.1":
        raise RuntimeError("Release requires pinned tauri-cli 2.13.1")
    with signing_environment(os.environ) as child:
        subprocess.run(command, env=child, check=True)
        notarize_dmg(release_dmg(args), child)
        verify_artifacts(args, child)


if __name__ == "__main__":
    # Let context managers remove the key on ordinary runner cancellation as well as failure.
    def cancelled(signum: int, frame: object) -> None:
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, cancelled)
    try:
        main(sys.argv[1:])
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        # Never dump environments or subprocess output (which may contain credentials).
        sys.exit(str(error) if isinstance(error, RuntimeError) else "Release build failed")
