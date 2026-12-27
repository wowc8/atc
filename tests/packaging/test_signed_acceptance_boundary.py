"""Nonshipping acceptance admission, artifact isolation and receipt regressions."""

import argparse
import errno
import importlib.util
import json
import plistlib
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "packaged_update_fixture", ROOT / "scripts/packaged_update_fixture.py"
)
assert spec and spec.loader
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


class SignedAcceptanceBoundaryTests(unittest.TestCase):
    def test_unreadable_socket_directory_cannot_prove_cleanup(self) -> None:
        with (
            patch.object(fixture.os, "scandir", side_effect=PermissionError("denied")),
            self.assertRaises(PermissionError),
        ):
            fixture.tmux_servers(Path("/fixture"))

    def test_real_empty_unix_listener_blocks_cleanup_until_closed(self) -> None:
        # Model exit-empty=off without launching tmux or a child: an empty server
        # still listens on its Unix socket, irrespective of list-sessions status.
        with tempfile.TemporaryDirectory(dir="/private/tmp", prefix="atc-socket-") as d:
            root = Path(d)
            (root / "tmux").mkdir()
            path = root / "tmux/default"
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                server.bind(str(path))
                server.listen(1)
                self.assertEqual(fixture.tmux_servers(root), [str(path)])
            self.assertEqual(fixture.tmux_servers(root), [])

    def test_unproven_and_stale_donors_refused_before_build_or_execution(self) -> None:
        # Neither an old HEAD nor a claim of this checkout's HEAD establishes
        # where the preserved backend/frontend were built. Existing flat hash
        # inventories are deliberately insufficient even when bytes match.
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            donor = root / "ATC.app"
            donor.mkdir()
            (donor / "atc-server").write_bytes(b"compatible but unproven backend")
            for claimed_head in ("stale-reviewed-head", "current-reviewed-head", None):
                inventory = root / "provenance.json"
                inventory.write_text(
                    json.dumps(
                        {
                            "source_head": claimed_head,
                            "source_native_hashes": fixture.snapshot(
                                fixture.ROOT / "src-tauri/src"
                            ),
                            "donor_hashes": fixture.snapshot(donor),
                        }
                    )
                )
                args = argparse.Namespace(
                    donor_app=donor,
                    baseline_app=donor,
                    candidate_app=donor,
                    baseline_provenance=inventory,
                    candidate_provenance=inventory,
                    output=root / "output",
                )
                for entrypoint in (fixture.build, fixture.run_fixture):
                    with (
                        self.subTest(head=claimed_head, entrypoint=entrypoint.__name__),
                        patch.object(fixture, "command") as execute,
                        patch.object(fixture, "verify_codesign") as verify,
                        self.assertRaisesRegex(ValueError, "reviewed-source.*unavailable"),
                    ):
                        entrypoint(args)
                    execute.assert_not_called()
                    verify.assert_not_called()
                    self.assertFalse(args.output.exists())

    def test_failed_socket_inspection_is_incomplete(self) -> None:
        with (
            patch.object(fixture, "tmux_socket_paths", return_value=[Path("/fixture/tmux/socket")]),
            patch.object(fixture.socket, "socket") as socket_factory,
        ):
            probe = socket_factory.return_value.__enter__.return_value
            for error in (
                PermissionError(errno.EACCES, "denied"),
                TimeoutError(),
                FileNotFoundError(errno.ENOENT, "raced"),
            ):
                probe.connect.side_effect = error
                with (
                    self.subTest(error=error),
                    self.assertRaisesRegex(RuntimeError, "inspection incomplete"),
                ):
                    fixture.tmux_servers(Path("/fixture"))

    def test_empty_live_server_remains_live_despite_failed_session_query(self) -> None:
        with (
            patch.object(fixture, "tmux_socket_paths", return_value=[Path("/fixture/tmux/socket")]),
            patch.object(fixture.socket, "socket") as socket_factory,
            patch.object(fixture.subprocess, "run") as session_query,
        ):
            session_query.return_value.returncode = 1  # no sessions, server still alive
            probe = socket_factory.return_value.__enter__.return_value
            probe.connect.return_value = None
            self.assertEqual(fixture.tmux_servers(Path("/fixture")), ["/fixture/tmux/socket"])
            socket_factory.assert_called_once_with(socket.AF_UNIX, socket.SOCK_STREAM)
            session_query.assert_not_called()

    def test_refused_socket_connection_positively_observes_no_listener(self) -> None:
        with (
            patch.object(fixture, "tmux_socket_paths", return_value=[Path("/fixture/tmux/socket")]),
            patch.object(fixture.socket, "socket") as socket_factory,
        ):
            probe = socket_factory.return_value.__enter__.return_value
            probe.connect.side_effect = ConnectionRefusedError(errno.ECONNREFUSED, "closed")
            self.assertEqual(fixture.tmux_servers(Path("/fixture")), [])

    def test_staged_transport_rejects_http_credentials_and_downgrade(self) -> None:
        for url in (
            "http://127.0.0.1/feed",
            "https://token@example.com/feed",
            "https://example.com/feed#token",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                fixture.https_url(url)
        self.assertEqual(
            fixture.https_url("https://stage.example.test/candidate.json"),
            "https://stage.example.test/candidate.json",
        )
        with self.assertRaises(ValueError):
            fixture.HTTPSRedirect().redirect_request(
                None, None, 302, "", {}, "http://example.com/payload"
            )

    def test_fixture_requires_genuinely_newer_stable_version(self) -> None:
        fixture.validate_versions("0.1.1", "0.1.2")
        for versions in (
            ("0.1.0", "0.1.0"),
            ("0.1.0", "0.1.0-rc.31"),
            ("0.1.2", "0.1.1"),
            ("0.1.0", "09.0.0"),
        ):
            with self.subTest(versions=versions), self.assertRaises(ValueError):
                fixture.validate_versions(*versions)

    def test_advertised_version_never_substitutes_for_embedded_image(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "ATC.app"
            (app / "Contents/MacOS").mkdir(parents=True)
            (app / "Contents/MacOS/atc").write_bytes(
                b"--atc-acceptance-describe --initialize-owned-fixture acceptance_install"
            )
            with (app / "Contents/Info.plist").open("wb") as f:
                plistlib.dump(
                    {"CFBundleExecutable": "atc", "CFBundleShortVersionString": "9.0.0"}, f
                )
            response = type(
                "Output",
                (),
                {"stdout": json.dumps({"nonshipping_acceptance": True, "version": "0.1.0"})},
            )()
            with (
                patch.object(fixture, "command", return_value=response),
                self.assertRaisesRegex(ValueError, "version must agree"),
            ):
                fixture.image_info(app)

    def test_shipping_image_is_rejected_without_executing_unknown_cli(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "ATC.app"
            (app / "Contents/MacOS").mkdir(parents=True)
            (app / "Contents/MacOS/atc").write_bytes(b"ordinary shipping image")
            with (app / "Contents/Info.plist").open("wb") as f:
                plistlib.dump(
                    {"CFBundleExecutable": "atc", "CFBundleShortVersionString": "0.1.0"}, f
                )
            with (
                patch.object(fixture, "command") as execute,
                self.assertRaisesRegex(ValueError, "no image launched"),
            ):
                fixture.image_info(app)
            execute.assert_not_called()

    def test_new_shell_receipt_survives_old_shell_exit_without_old_installed_ipc(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            old = {"stage": "ready", "pid": 10, "version": "0.1.1"}
            new = {"stage": "ready", "pid": 20, "version": "0.1.2"}
            (root / "receipts.jsonl").write_text(
                json.dumps(old) + "\n" + json.dumps(new) + "\n" + '{"stage":'
            )
            self.assertEqual(fixture.wait_record(root, lambda r: r["pid"] != 10), new)

    def test_cold_restart_ignores_prior_expected_rollback_refusal(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            error = {"stage": "install_error", "pid": 10}
            ready = {"stage": "ready", "pid": 20}
            (root / "receipts.jsonl").write_text(
                json.dumps(error) + "\n" + json.dumps(ready) + "\n"
            )
            self.assertEqual(fixture.wait_record(root, lambda r: r["pid"] == 20, start=1), ready)

    def test_shipping_executable_contains_no_acceptance_entrypoints(self) -> None:
        binary = ROOT / "src-tauri/target/debug/atc"
        if not binary.is_file():
            self.skipTest(
                "build the ordinary desktop executable for artifact boundary verification"
            )
        data = binary.read_bytes()
        for entry in (
            b"--initialize-owned-fixture",
            b"--consent-disposable-signed-update",
            b"acceptance_install",
            b"fixture_root_invalid",
        ):
            self.assertNotIn(entry, data, entry.decode())


if __name__ == "__main__":
    unittest.main()
