"""Fail-closed updater/release source gates; no credentials or services required."""

import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "prepare_release", ROOT / "scripts/prepare_release.py"
)
assert spec and spec.loader
prepare_release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare_release)


class UpdaterUnavailableTests(unittest.TestCase):
    def test_provisioned_key_and_feed_do_not_enable_installation(self):
        config = json.loads((ROOT / "src-tauri/tauri.conf.json").read_text())
        self.assertIs(config["bundle"]["createUpdaterArtifacts"], True)
        updater = config["plugins"]["updater"]
        self.assertTrue(updater["pubkey"])
        self.assertEqual(
            updater["endpoints"],
            ["https://raw.githubusercontent.com/wowc8/atc/updater-feed/stable.json"],
        )
        self.assertIs(updater["requireSignedVersion"], True)
        self.assertNotIn("dangerousInsecureTransportProtocol", updater)
        cargo = (ROOT / "src-tauri/Cargo.toml").read_text()
        self.assertIn('tauri-plugin-updater = "=2.14.1"', cargo)

    def test_native_registration_has_check_permission_only(self):
        native = (ROOT / "src-tauri/src/lib.rs").read_text()
        self.assertIn("available: false", native)
        self.assertIn("tauri_plugin_updater::Builder::new().build()", native)
        permissions = json.loads((ROOT / "src-tauri/capabilities/default.json").read_text())[
            "permissions"
        ]
        self.assertEqual(
            [p for p in permissions if p.startswith("updater:")], ["updater:allow-check"]
        )

    def test_maintenance_protocol_is_compiled_and_exercised_in_ci(self):
        native = (ROOT / "src-tauri/src/lib.rs").read_text()
        self.assertIn("pub mod maintenance;", native)
        self.assertIn("Mutex<OwnedBackend<CommandChild>>", native)
        self.assertIn("owned.owns(generation)", native)
        workflow = (ROOT / ".github/workflows/release-contract.yml").read_text()
        self.assertIn(
            "cargo test --manifest-path tests/native-maintenance/Cargo.toml --locked maintenance::",
            workflow,
        )
        harness = (ROOT / "tests/native-maintenance/lib.rs").read_text()
        for module in ("maintenance", "process_group"):
            self.assertIn(f'#[path = "../../src-tauri/src/{module}.rs"]', harness)
            self.assertIn(f"pub mod {module};", harness)
        self.assertNotIn("rustc --edition=2021 --test src-tauri/src/maintenance.rs", workflow)
        # This protocol is NOT permission to install or restart from IPC.
        self.assertIn("signed_update::updater_install_confirmed", native)
        signed = (ROOT / "src-tauri/src/signed_update.rs").read_text()
        self.assertIn("const SIGNED_FIXTURE_ACCEPTED: bool = false;", signed)
        entry = signed.split("pub(crate) async fn updater_install_confirmed(", 1)[1]
        self.assertLess(entry.index("install_gate(confirmed)"), entry.index("slot.verified.take()"))
        self.assertLess(entry.index("install_gate(confirmed)"), entry.index("spawn_blocking"))
        self.assertIn("fn install_gate_fails_closed_before_any_mutation()", signed)
        workflow = (ROOT / ".github/workflows/native-maintenance.yml").read_text()
        self.assertIn("cargo test --manifest-path src-tauri/Cargo.toml --locked --lib", workflow)
        self.assertNotIn("download_and_install", native)

    def test_frontend_cannot_install_or_restart(self):
        hook = (ROOT / "frontend/src/hooks/useUpdater.ts").read_text()
        self.assertIn("canInstall: false", hook)
        for forbidden in (
            "@tauri-apps/plugin-updater",
            "@tauri-apps/plugin-process",
            "setInterval",
            "relaunch(",
        ):
            self.assertNotIn(forbidden, hook)

    def test_tag_metadata_handles_all_semver_channels(self):
        for tag, expected in (
            ("v1.0.0", False),
            ("v1.0.0+build-rc.1", False),
            ("v1.0.0-rc.10", True),
            ("v1.0.0-beta.2", True),
        ):
            with self.subTest(tag=tag):
                self.assertEqual(prepare_release.release_metadata(tag), (tag[1:], expected))
        for tag in ("v01.0.0", "v1.0.0-rc.01", "v1.0", "1.0.0", "v1.0.0\n"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                prepare_release.release_metadata(tag)

    def test_workflow_uses_version_and_channel_metadata(self):
        workflow = (ROOT / ".github/workflows/release.yml").read_text()
        self.assertIn("python3 scripts/prepare_release.py", workflow)
        self.assertIn("--config ${{ github.workspace }}/.generated-release-config.json", workflow)
        self.assertIn("steps.release_metadata.outputs.prerelease", workflow)
        self.assertNotIn("contains(github.ref_name, '-rc')", workflow)

    def test_contract_names_signature_acceptance_gates(self):
        contract = (ROOT / "docs/signed-updater.md").read_text()
        for required in (
            "TAURI_SIGNING_PRIVATE_KEY",
            "TAURI_SIGNING_PRIVATE_KEY_PASSWORD",
            "plugins.updater.pubkey",
            "invalid/missing/wrong-key signature",
            "rc.10 > rc.9",
            "active work blocks installation",
        ):
            with self.subTest(required=required):
                self.assertIn(required, contract)
