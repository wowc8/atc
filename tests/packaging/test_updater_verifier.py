"""Verifier installation contracts: exercise shell failure paths without root/network."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
INSTALL = ROOT / "scripts/install_minisign.sh"


class VerifierInstallationTests(unittest.TestCase):
    def run_installer(self, fail="", runner="Linux"):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log = root / "calls"
            # Only replace external installation commands, preserving real shell,
            # mktemp and cleanup. No production keys or signatures are involved.
            stub = root / "stub"
            stub.write_text('''#!/bin/bash
printf '%s %s\\n' "${0##*/}" "$*" >> "$CALL_LOG"
if [[ "${0##*/}" == "$FAIL_COMMAND" ]]; then exit 17; fi
if [[ "${0##*/}" == sha256sum ]]; then cat >/dev/null; fi
''')
            stub.chmod(0o755)
            for name in ("sudo", "curl", "sha256sum", "tar", "cmake", "minisign", "brew"):
                (root / name).symlink_to(stub)
            result = subprocess.run(
                ["bash", str(INSTALL)], capture_output=True, text=True,
                env={**os.environ, "PATH": f"{root}:/usr/bin:/bin",
                     "CALL_LOG": str(log), "FAIL_COMMAND": fail, "RUNNER_OS": runner},
            )
            return result, log.read_text()

    def test_linux_builds_pinned_upstream_and_checks_installed_verifier(self):
        result, calls = self.run_installer()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("libsodium-dev", calls)
        self.assertIn("https://github.com/jedisct1/minisign/archive/refs/tags/0.11.tar.gz", calls)
        self.assertLess(calls.index("sha256sum --check --strict"), calls.index("tar -xzf"))
        self.assertIn("sudo install -m 0755", calls)
        self.assertTrue(calls.endswith("minisign -v\n"))
        self.assertNotIn("apt-get install -y minisign", calls)

    def test_download_or_checksum_failure_stops_before_extraction(self):
        for command in ("curl", "sha256sum"):
            with self.subTest(command=command):
                result, calls = self.run_installer(fail=command)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("tar -xzf", calls)
                self.assertNotIn("sudo install", calls)

    def test_build_failure_does_not_install_or_continue(self):
        result, calls = self.run_installer(fail="cmake")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("sudo install", calls)
        self.assertNotIn("minisign -v", calls)

    def test_macos_preserves_homebrew(self):
        result, calls = self.run_installer(runner="macOS")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, "brew install minisign\nminisign -v\n")

    def test_all_release_consumers_install_before_verifying(self):
        import yaml
        for filename, jobs in (("release.yml", ("build", "updater-manifest")),
                               ("publish-updater-feed.yml", ("publish",))):
            workflow = yaml.safe_load((ROOT / ".github/workflows" / filename).read_text())
            for job in jobs:
                with self.subTest(workflow=filename, job=job):
                    steps = workflow["jobs"][job]["steps"]
                    installs = [i for i, step in enumerate(steps)
                                if step.get("run") == "bash scripts/install_minisign.sh"]
                    self.assertEqual(len(installs), 1)
                    consumers = [i for i, step in enumerate(steps)
                                 if "scripts/updater_feed.py" in step.get("run", "")
                                 or "tauri-apps/tauri-action@" in step.get("uses", "")]
                    self.assertTrue(consumers)
                    self.assertLess(installs[0], min(consumers))
                    self.assertNotIn("continue-on-error", steps[installs[0]])


if __name__ == "__main__":
    unittest.main()
