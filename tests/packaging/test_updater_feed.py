"""Isolated signed feed contracts; never reads signing custody or starts ATC."""

import base64
import importlib.util
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("updater_feed", ROOT / "scripts/updater_feed.py")
assert spec and spec.loader
feed = importlib.util.module_from_spec(spec)
spec.loader.exec_module(feed)


class UpdaterFeedTests(unittest.TestCase):
    def test_channel_and_semver_order(self):
        for tag, channel in (
            ("v1.0.0", "stable"),
            ("v1.0.0+build-rc", "stable"),
            ("v1.0.0-beta.2", "prerelease"),
        ):
            self.assertEqual(feed.channel(tag), channel)
        for older, newer in (
            ("0.1.0-rc.30", "0.1.0"),
            ("0.1.0", "0.1.1"),
            ("1.0.0-rc.9", "1.0.0-rc.10"),
            ("1.0.0-rc.10", "1.0.0"),
            ("1.0.0", "1.1.0-alpha"),
        ):
            self.assertLess(feed.version_key(older), feed.version_key(newer))
        self.assertEqual(feed.version_key("1.0.0+a"), feed.version_key("1.0.0+b"))
        for value in ("v01.0.0", "v1.0.0-rc.01", "v1.0.0\n", "../x"):
            with self.assertRaises(ValueError):
                feed.channel(value)

    def fixture(self, root, version="1.0.0-rc.10"):
        for filename in feed.asset_names(version).values():
            (root / filename).write_bytes(b"signed payload fixture")
            (root / (filename + ".sig")).write_text(base64.b64encode(b"signature fixture").decode())

    def test_complete_manifest_verifies_every_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.fixture(root)
            with patch.object(feed, "verify_payload") as verify:
                manifest = feed.build_manifest(
                    "v1.0.0-rc.10", root, "2026-12-26T08:00:00Z", "notes"
                )
            self.assertEqual(verify.call_count, 3)
            self.assertEqual(manifest["version"], "1.0.0-rc.10")
            self.assertEqual(
                set(manifest["platforms"]), {"darwin-aarch64", "darwin-x86_64", "linux-x86_64"}
            )
            for item in manifest["platforms"].values():
                self.assertTrue(
                    item["url"].startswith(
                        "https://github.com/wowc8/atc/releases/download/v1.0.0-rc.10/ATC_1.0.0-rc.10_"
                    )
                )
                self.assertTrue(item["signature"])
                self.assertNotIn(".dmg", item["url"])

    def test_missing_empty_or_rejected_signature_never_builds_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.fixture(root)
            name = next(iter(feed.asset_names("1.0.0-rc.10").values()))
            signature = root / (name + ".sig")
            for contents in ("", "not-base64"):
                signature.write_text(contents)
                with self.assertRaises(ValueError):
                    feed.build_manifest("v1.0.0-rc.10", root, "2026-12-26T08:00:00Z", "")
            signature.unlink()
            with self.assertRaises(ValueError):
                feed.build_manifest("v1.0.0-rc.10", root, "2026-12-26T08:00:00Z", "")
            self.fixture(root)
            with (
                patch.object(feed, "verify_payload", side_effect=RuntimeError("rejected")),
                self.assertRaises(RuntimeError),
            ):
                feed.build_manifest("v1.0.0-rc.10", root, "2026-12-26T08:00:00Z", "")

    def test_minisign_verification_uses_public_key_and_decoded_box(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = Path(directory) / "payload"
            payload.write_bytes(b"fixture")
            sig = base64.b64encode(b"untrusted comment: test\nRW...\n").decode()
            with patch.object(feed.subprocess, "run") as run:
                feed.verify_payload(payload, sig)
            args = run.call_args.args[0]
            self.assertEqual(args[:3], ["minisign", "-Vm", str(payload)])
            self.assertIn("-p", args)
            self.assertIn("-x", args)
            self.assertTrue(run.call_args.kwargs["check"])
            with patch.object(
                feed.subprocess,
                "run",
                side_effect=subprocess.CalledProcessError(1, "minisign", stderr="untrusted text"),
            ):
                with self.assertRaisesRegex(RuntimeError, "signature rejected") as error:
                    feed.verify_payload(payload, sig)
                self.assertNotIn("untrusted text", str(error.exception))

    def test_channel_publication_never_regresses_or_sends_rc_to_stable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = {"version": "1.0.0-rc.10"}
            (root / "prerelease.json").write_text(json.dumps(old))
            self.assertEqual(feed.advance_channels({"version": "1.0.0-rc.9"}, root), [])
            self.assertFalse((root / "stable.json").exists())
            self.assertEqual(
                feed.advance_channels({"version": "1.0.0"}, root), ["stable", "prerelease"]
            )
            self.assertEqual(json.loads((root / "stable.json").read_text())["version"], "1.0.0")
            self.assertEqual(feed.advance_channels({"version": "1.0.0+build"}, root), [])

    def test_release_override_sets_native_version_and_channel(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            script = root / "scripts/prepare_release.py"
            shutil.copyfile(ROOT / "scripts/prepare_release.py", script)
            for tag, channel in (("v1.0.0-rc.10", "prerelease"), ("v1.0.0+build-rc", "stable")):
                output = root / "output"
                subprocess.run(
                    [sys.executable, str(script)],
                    check=True,
                    env={**os.environ, "GITHUB_REF_NAME": tag, "GITHUB_OUTPUT": str(output)},
                )
                override = json.loads((root / ".generated-release-config.json").read_text())
                self.assertEqual(override["version"], tag[1:])
                self.assertEqual(
                    override["plugins"]["updater"]["endpoints"], [feed.endpoint(channel)]
                )

    def test_signed_version_is_mandatory_and_exact(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = Path(directory) / "payload"
            payload.write_bytes(b"fixture")
            for comment, accepted in (
                ("timestamp:1\tversion:1.0.0", True),
                ("timestamp:1\tversion:0.9.0", False),
                ("timestamp:1", False),
                ("version:1.0.0\tversion:0.9.0", False),
            ):
                sig = base64.b64encode(
                    (
                        "untrusted comment: test\nRW...\ntrusted comment: " + comment + "\nRW...\n"
                    ).encode()
                ).decode()
                with patch.object(feed.subprocess, "run"):
                    if accepted:
                        feed.verify_payload(payload, sig, "1.0.0")
                    else:
                        with self.assertRaises(ValueError):
                            feed.verify_payload(payload, sig, "1.0.0")

    def test_actual_tarball_reuses_trust_and_architecture_gates(self):
        import verify_updater_payload as native

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".generated-release-config.json").write_text(
                json.dumps({"version": "1.0.0-rc.10"})
            )
            bundle = root / "src-tauri/target/aarch64-apple-darwin/release/bundle/macos"
            bundle.mkdir(parents=True)
            app = root / "input/ATC.app"
            (app / "Contents").mkdir(parents=True)
            (app / "Contents/Info.plist").write_bytes(
                plistlib.dumps(
                    {"CFBundleShortVersionString": "1.0.0-rc.10", "CFBundleExecutable": "ATC"}
                )
            )
            payload = bundle / "ATC.app.tar.gz"
            with tarfile.open(payload, "w:gz") as archive:
                archive.add(app, arcname="ATC.app")
            Path(str(payload) + ".sig").write_text("fixture")
            with (
                patch.object(native, "ROOT", root),
                patch.object(native, "verify_payload") as signature,
                patch.object(native, "verify_app") as trust,
                patch.object(native, "checked_output") as arch,
            ):
                native.verify_macos_payload("aarch64-apple-darwin")
                signature.assert_called_once_with(payload, "fixture", "1.0.0-rc.10")
                trust.assert_called_once()
                self.assertEqual(arch.call_count, 2)
                self.assertEqual(arch.call_args.args[0][-2:], ["-verify_arch", "arm64"])
                signature.side_effect = RuntimeError("signature rejected")
                trust.reset_mock()
                with self.assertRaises(RuntimeError):
                    native.verify_macos_payload("aarch64-apple-darwin")
                trust.assert_not_called()

    def test_release_workflow_gates_and_config_channel(self):
        workflow = (ROOT / ".github/workflows/release.yml").read_text()
        for required in (
            "secrets.TAURI_SIGNING_PRIVATE_KEY",
            "secrets.TAURI_SIGNING_PRIVATE_KEY_PASSWORD",
            "releaseDraft: true",
            "includeUpdaterJson: false",
            "needs: build",
            "scripts/updater_feed.py",
            "--bundles app,dmg",
        ):
            self.assertIn(required, workflow)
        publish = (ROOT / ".github/workflows/publish-updater-feed.yml").read_text()
        for required in (
            "workflow_dispatch:",
            "acceptance_commit",
            "updater-publication",
            "isDraft",
            "updater-feed",
        ):
            self.assertIn(required, publish)
        config = json.loads((ROOT / "src-tauri/tauri.conf.json").read_text())
        self.assertTrue(config["bundle"]["createUpdaterArtifacts"])
        self.assertTrue(config["plugins"]["updater"]["pubkey"])
        self.assertEqual(config["plugins"]["updater"]["endpoints"], [feed.endpoint("stable")])
