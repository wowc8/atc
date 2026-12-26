"""Fail-closed source gates; no signing keys or production services required.

Run: python3 -m unittest discover -s tests/packaging -p test_updater_unavailable.py
These gates must be replaced with signature/feed/lifecycle acceptance tests in
any PR that intentionally enables the updater (see docs/signed-updater.md).
"""

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class UpdaterUnavailableTests(unittest.TestCase):
    def test_no_unsigned_or_placeholder_updater_configuration(self):
        config = json.loads((ROOT / "src-tauri/tauri.conf.json").read_text())
        self.assertIs(config["bundle"]["createUpdaterArtifacts"], False)
        self.assertNotIn("updater", config.get("plugins", {}))
        cargo = (ROOT / "src-tauri/Cargo.toml").read_text()
        self.assertNotIn("tauri-plugin-updater", cargo)

    def test_native_availability_is_registered_but_never_enables_delivery(self):
        native = (ROOT / "src-tauri/src/lib.rs").read_text()
        self.assertIn("fn updater_availability", native)
        self.assertIn("available: false", native)
        handler = native.split("tauri::generate_handler![", 1)[1].split("]", 1)[0]
        self.assertIn("updater_availability", handler)
        self.assertNotIn("tauri_plugin_updater", native)

    def test_legacy_frontend_callers_cannot_install_or_restart(self):
        hook = (ROOT / "frontend/src/hooks/useUpdater.ts").read_text()
        self.assertNotIn("@tauri-apps/plugin-updater", hook)
        self.assertNotIn("@tauri-apps/plugin-process", hook)
        self.assertNotIn("setInterval", hook)
        self.assertNotIn("relaunch(", hook)
        self.assertIn('updateInfo: null', hook)

    def test_contract_names_credentials_and_signature_acceptance_gates(self):
        contract = (ROOT / "docs/signed-updater.md").read_text()
        for required in (
            "TAURI_SIGNING_PRIVATE_KEY", "TAURI_SIGNING_PRIVATE_KEY_PASSWORD",
            "plugins.updater.pubkey", "invalid/missing/wrong-key signature",
            "rc.10 > rc.9", "active work blocks installation",
        ):
            with self.subTest(required=required):
                self.assertIn(required, contract)
