"""Nonshipping acceptance admission, artifact isolation and receipt regressions."""

import argparse
import copy
import errno
import importlib.util
import io
import json
import plistlib
import socket
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "packaged_update_fixture", ROOT / "scripts/packaged_update_fixture.py"
)
assert spec and spec.loader
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


class SignedAcceptanceBoundaryTests(unittest.TestCase):
    def test_terminal_retention_requires_explicit_case_and_no_new_resources(self) -> None:
        before = {"socket:1": "server-birth", "pane:%0": "shell-birth"}
        self.assertEqual(fixture.classify_terminal_retention({}, {}, explicit=False), {})
        with self.assertRaisesRegex(AssertionError, "empty terminal precondition"):
            fixture.classify_terminal_retention(before, {}, explicit=False)
        self.assertEqual(fixture.classify_terminal_retention(before, before, explicit=True), before)
        self.assertEqual(fixture.classify_terminal_retention(before, {}, explicit=True), {})
        for after in (
            {**before, "pane:%1": "new-shell"},
            {**before, "pane:%0": "reused-pid-new-birth"},
            {"socket:2": "server-without-sessions"},
        ):
            with (
                self.subTest(after=after),
                self.assertRaisesRegex(AssertionError, "new or changed terminal resource"),
            ):
                fixture.classify_terminal_retention(before, after, explicit=True)

    def test_retained_process_exemption_never_hides_other_app_resources(self) -> None:
        rows = ["10 1 tmux", "11 10 zsh /fixture/home", "20 1 /fixture/backend"]
        retained = {
            "process:/fixture/tmux/default:10": "birth",
            "process:/fixture/tmux/default:11": "birth",
        }
        self.assertEqual(fixture.unclassified_process_rows(rows, {}), rows)
        self.assertEqual(fixture.unclassified_process_rows(rows, retained), rows[2:])
        self.assertEqual(
            fixture.unclassified_process_rows(rows, {"socket:/fixture/tmux/default": "10"}), rows
        )

    def test_terminal_inventory_errors_never_become_empty(self) -> None:
        with (
            patch.object(fixture, "tmux_servers", side_effect=PermissionError),
            self.assertRaises(PermissionError),
        ):
            fixture.terminal_inventory(Path("/unused"))

    def test_attributable_inventory_covers_panes_descendants_and_orphans(self) -> None:
        root = Path("/fixture")
        path = root / "tmux/default"
        uid = fixture.os.getuid()
        birth = "Wed Dec 30 20:00:00 2026"
        rows = f"10 1 {uid} {birth} tmux\n11 10 {uid} {birth} zsh\n12 11 {uid} {birth} worker"
        queries = []

        def execute(argv, **kwargs):
            queries.append(argv)
            if argv[0] == "/bin/ps":
                value = rows
            elif argv[-1] == "ATC_HOME":
                value = "ATC_HOME=/fixture/home"
            elif argv[-1] == "TMUX_TMPDIR":
                value = "TMUX_TMPDIR=/fixture/tmux"
            else:
                value = "10\t$0\t@0\t%0\t11"
            return subprocess.CompletedProcess(argv, 0, value, "")

        identity = type("Stat", (), {"st_dev": 1, "st_ino": 2, "st_uid": uid})()
        with (
            patch.object(fixture, "tmux_servers", return_value=[str(path)]),
            patch.object(fixture, "command", side_effect=execute),
            patch.object(Path, "stat", return_value=identity),
        ):
            before = fixture.terminal_inventory(root)
        self.assertEqual(len(before), 5)
        self.assertIn(f"process:{path}:12", before)
        for argv in queries[1:]:
            self.assertEqual(argv[:4], ["tmux", "-N", "-S", str(path)])
        # Server disappears but its detached shell and worker remain: inventory
        # cannot silently treat the absent socket as complete terminal closure.
        rows = f"11 1 {uid} {birth} zsh\n12 11 {uid} {birth} worker"
        with (
            patch.object(fixture, "tmux_servers", return_value=[]),
            patch.object(fixture, "command", side_effect=execute),
        ):
            after = fixture.terminal_inventory(root, before)
        self.assertEqual(len(after), 2)
        with self.assertRaisesRegex(AssertionError, "new or changed"):
            fixture.classify_terminal_retention(before, after, explicit=True)

    def test_sessionless_or_unattributed_terminal_never_gets_exemption(self) -> None:
        root = Path("/fixture")
        uid = fixture.os.getuid()
        identity = type("Stat", (), {"st_dev": 1, "st_ino": 2, "st_uid": uid})()
        for environment, panes in (("wrong", ""), ("correct", "")):

            def execute(argv, environment=environment, panes=panes, **kwargs):
                if argv[0] == "/bin/ps":
                    value = f"10 1 {uid} Wed Dec 30 20:00:00 2026 tmux"
                elif argv[-1] in ("ATC_HOME", "TMUX_TMPDIR"):
                    name = argv[-1]
                    suffix = "home" if name == "ATC_HOME" else "tmux"
                    value = f"{name}=/fixture/{suffix}" if environment == "correct" else "wrong"
                else:
                    value = panes
                return subprocess.CompletedProcess(argv, 0, value, "")

            with (
                self.subTest(environment=environment),
                patch.object(fixture, "tmux_servers", return_value=["/fixture/tmux/default"]),
                patch.object(fixture, "command", side_effect=execute),
                patch.object(Path, "stat", return_value=identity),
                self.assertRaises(ValueError),
            ):
                fixture.terminal_inventory(root)

    def test_manual_consent_wait_only_extends_exact_lifetime_observation(self) -> None:
        for events in ([], [object()]):
            queue = MagicMock()
            queue.control.side_effect = [[], events]
            diagnostic: dict[str, Any] = {}
            with (
                patch.object(fixture.select, "kqueue", return_value=queue),
                patch.object(fixture, "quit_pid") as quit_menu,
            ):
                quit_menu.return_value = subprocess.CompletedProcess([], 0, b"", b"")
                if events:
                    fixture.quit_and_wait(33372, diagnostic, wait_seconds=180)
                else:
                    with self.assertRaises(TimeoutError):
                        fixture.quit_and_wait(33372, diagnostic, wait_seconds=180)
            quit_menu.assert_called_once_with(33372)
            self.assertEqual(queue.control.call_args.args, (None, 1, 180))
            self.assertEqual(diagnostic["wait_seconds"], 180)
            self.assertEqual(diagnostic["complete"], bool(events))
            queue.close.assert_called_once()

    def test_manual_consent_wait_rejects_unbounded_values_before_ui(self) -> None:
        for value in (0, 34, 301, True, 35.5):
            with (
                patch.object(fixture, "quit_pid") as quit_menu,
                patch.object(fixture.select, "kqueue") as queue,
                self.assertRaises(ValueError),
            ):
                fixture.quit_and_wait(33372, wait_seconds=value)
            quit_menu.assert_not_called()
            queue.assert_not_called()

    def test_quit_keeps_exact_pid_menu_action_and_command_timeout(self) -> None:
        output = subprocess.CompletedProcess(["osascript"], 0, b"out", b"err")
        with patch.object(fixture, "command", return_value=output) as execute:
            self.assertIs(fixture.quit_pid(33372), output)
        argv = execute.call_args.args[0]
        self.assertEqual(argv[:2], ["/usr/bin/osascript", "-e"])
        self.assertEqual(
            argv[2],
            'tell application "System Events" to tell '
            "(first application process whose unix id is 33372) "
            'to click menu item "Quit ATC" of menu 1 of menu bar item "ATC" of menu bar 1',
        )
        self.assertEqual(execute.call_args.kwargs, {"capture_output": True, "timeout": 15})

    def test_quit_command_failure_retains_output_and_exact_exit_observation(self) -> None:
        for error in (
            subprocess.CalledProcessError(1, ["osascript"], b"out", b"AX failure\xff"),
            subprocess.TimeoutExpired(["osascript"], 15, b"partial", b"timed out"),
        ):
            with self.subTest(error=type(error).__name__):
                queue = MagicMock()
                event = type("Event", (), {"ident": 33372, "filter": -5, "fflags": 1})()
                queue.control.side_effect = [[], [event]]
                diagnostic: dict[str, Any] = {}
                with (
                    patch.object(fixture.select, "kqueue", return_value=queue),
                    patch.object(fixture, "quit_pid", side_effect=error) as quit_menu,
                    self.assertRaises(type(error)) as raised,
                ):
                    fixture.quit_and_wait(33372, diagnostic)
                self.assertIs(raised.exception, error)
                quit_menu.assert_called_once_with(33372)
                self.assertEqual(diagnostic["phase"], "menu_command")
                self.assertFalse(diagnostic["complete"])
                self.assertEqual(bytes.fromhex(diagnostic["command_stderr_hex"]), error.stderr)
                self.assertEqual(bytes.fromhex(diagnostic["command_stdout_hex"]), error.stdout)
                self.assertEqual(diagnostic["exit_events_after_command_error"][0]["ident"], 33372)
                self.assertEqual(queue.control.call_args.args, (None, 1, 0))
                queue.close.assert_called_once()

    def test_quit_observation_failure_does_not_mask_original_command_error(self) -> None:
        queue = MagicMock()
        queue.control.side_effect = [[], PermissionError(errno.EACCES, "denied")]
        error = subprocess.CalledProcessError(1, ["osascript"], stderr=b"missing menu")
        diagnostic: dict[str, Any] = {}
        with (
            patch.object(fixture.select, "kqueue", return_value=queue),
            patch.object(fixture, "quit_pid", side_effect=error),
            self.assertRaises(subprocess.CalledProcessError) as raised,
        ):
            fixture.quit_and_wait(33372, diagnostic)
        self.assertIs(raised.exception, error)
        self.assertEqual(diagnostic["exit_observation_errno"], errno.EACCES)
        self.assertFalse(diagnostic["complete"])
        queue.close.assert_called_once()

    def test_quit_wait_keeps_existing_timeout_and_requires_exit(self) -> None:
        for events in ([], [object()]):
            with self.subTest(exited=bool(events)):
                queue = MagicMock()
                queue.control.side_effect = [[], events]
                diagnostic: dict[str, Any] = {}
                output = subprocess.CompletedProcess(["osascript"], 0, b"", b"")
                with (
                    patch.object(fixture.select, "kqueue", return_value=queue),
                    patch.object(fixture, "quit_pid", return_value=output),
                ):
                    if events:
                        fixture.quit_and_wait(33372, diagnostic)
                    else:
                        with self.assertRaises(TimeoutError):
                            fixture.quit_and_wait(33372, diagnostic)
                self.assertEqual(diagnostic["complete"], bool(events))
                self.assertEqual(queue.control.call_args.args, (None, 1, 35))
                self.assertEqual(diagnostic["command_returncode"], 0)
                self.assertGreaterEqual(diagnostic["finished_ns"], diagnostic["started_ns"])
                queue.close.assert_called_once()

    @staticmethod
    def rollback_receipts() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        # Recorded native rollback shape: error reason and status are separate.
        baseline = {
            "pid": 29408,
            "version": "0.1.1",
            "value": {
                "backend_pid": 29412,
                "identity": {
                    "instance_id": "48a93a2e-28b1-5eb6-b272-5baacdaa571b",
                    "generation": "d1220c15-84bc-4423-b4b3-99d1584633aa",
                },
            },
        }
        terminal = {
            "pid": 29408,
            "version": "0.1.1",
            "stage": "install_error",
            "value": {"reason": "installed_bundle_check_failed"},
        }
        diagnostic = {
            "pid": 29408,
            "version": "0.1.1",
            "stage": "install_error_status",
            "value": {
                "status": {
                    "pid": 29408,
                    "version": "0.1.1",
                    "backend_pid": 29457,
                    "generation": 3,
                    "pending": False,
                    "controller_ready": True,
                    "identity": {
                        "instance_id": "48a93a2e-28b1-5eb6-b272-5baacdaa571b",
                        "generation": "7f6dc68d-5836-48ef-b9d4-cb71aabfac7d",
                    },
                }
            },
        }
        return terminal, diagnostic, baseline

    def test_recorded_rollback_schema_preserves_both_receipts(self) -> None:
        terminal, diagnostic, baseline = self.rollback_receipts()
        before = copy.deepcopy((terminal, diagnostic, baseline))
        self.assertEqual(
            fixture.rollback_status(terminal, diagnostic, baseline), diagnostic["value"]["status"]
        )
        self.assertEqual((terminal, diagnostic, baseline), before)
        self.assertNotIn("status", terminal["value"])

    def test_missing_failed_or_mismatched_rollback_status_refuses(self) -> None:
        terminal, diagnostic, baseline = self.rollback_receipts()
        value: Any
        for value in ({}, {"status_error": "maintenance_transport_timeout"}, {"status": None}):
            bad = {**diagnostic, "value": value}
            with self.subTest(value=value), self.assertRaises(ValueError):
                fixture.rollback_status(terminal, bad, baseline)
        for key, value in (
            ("generation", 2),
            ("pending", True),
            ("backend_pid", 29412),
            ("backend_pid", None),
            ("pid", 42),
            ("version", "0.1.2"),
            ("controller_ready", False),
            ("identity", baseline["value"]["identity"]),
        ):
            bad = copy.deepcopy(diagnostic)
            bad["value"]["status"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                fixture.rollback_status(terminal, bad, baseline)
        for key, value in (("pid", 42), ("version", "0.1.2")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                fixture.rollback_status(terminal, {**diagnostic, key: value}, baseline)
        terminal["value"]["reason"] = "different_failure"
        with self.assertRaises(ValueError):
            fixture.rollback_status(terminal, diagnostic, baseline)

    def test_waits_for_delayed_status_after_original_error(self) -> None:
        terminal, diagnostic, _ = self.rollback_receipts()
        with (
            patch.object(fixture, "records", side_effect=[[terminal], [terminal, diagnostic]]),
            patch.object(fixture.time, "sleep"),
        ):
            self.assertEqual(
                fixture.wait_record(
                    Path("/fixture"), lambda r: r["stage"] == "install_error_status", start=1
                ),
                diagnostic,
            )

    def test_install_error_is_recorded_before_fallible_status_diagnostics(self) -> None:
        source = (ROOT / "src-tauri/tests/signed_update_acceptance.rs").read_text()
        script = source.split('const SCRIPT: &str = r#"', 1)[1].split('"#;', 1)[0]
        # Execute the actual injected script with IPC doubles, no app/backend launch.
        runner = r"""
const vm = require('node:vm');
const fs = require('node:fs');
const script = fs.readFileSync(0, 'utf8');
(async () => {
  for (const statusFails of [true, false]) {
    const records = []; let callback; let reads = 0;
    const invoke = async (command, args) => {
      if (command === 'acceptance_record') { records.push(args); return; }
      if (command === 'acceptance_status') {
        if (++reads > 1 && statusFails) throw 'maintenance_transport_timeout';
        return {pending:false, controller_ready:true};
      }
      if (command === 'updater_install_confirmed') throw 'verified_update_required';
      if (command === 'updater_prepare') {
        return {state:'verified',install_enabled:true,candidate_id:1};
      }
      if (command === 'acceptance_install') {
        if (!args.confirmed) throw 'maintenance_confirmation_required';
        if (args.candidateId !== 1) throw 'updater_candidate_changed';
        throw 'maintenance_checkpoint_bundle_saved_graph_mismatch';
      }
      throw Error('unexpected command');
    };
    vm.runInNewContext(script, {window:{__TAURI_INTERNALS__:{invoke}},setTimeout:f=>{callback=f;}});
    await callback();
    const errors = records.filter(r=>r.stage.startsWith('install_error'));
    if (errors[0]?.stage !== 'install_error' ||
        errors[0]?.value.reason !== 'maintenance_checkpoint_bundle_saved_graph_mismatch') {
      throw Error(JSON.stringify(records));
    }
    if (errors[1]?.stage !== 'install_error_status' || records.some(r=>r.stage==='error')) {
      throw Error(JSON.stringify(records));
    }
    if (statusFails && errors[1].value.status_error !== 'maintenance_transport_timeout') {
      throw Error(JSON.stringify(records));
    }
  }
})().catch(e=>{ console.error(e); process.exitCode=1; });
"""
        result = subprocess.run(
            ["node", "-e", runner], input=script, text=True, capture_output=True, check=False
        )
        self.assertEqual(result.returncode, 0, result.stderr)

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

    def test_unproven_donor_refused_before_execution(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            args = argparse.Namespace(build_root=root, reviewed_head="a" * 40)
            with (
                patch.object(fixture, "reviewed_source", return_value=b"not a receipt"),
                patch.object(fixture, "command") as execute,
                patch.object(fixture, "verify_codesign") as verify,
                self.assertRaisesRegex(ValueError, "provenance unavailable"),
            ):
                fixture.run_fixture(args)
            execute.assert_not_called()
            verify.assert_not_called()

    def test_stale_and_dirty_source_refused_before_build_effects(self) -> None:
        head = "a" * 40
        for current, dirty in (("b" * 40, b""), (head, b" M src/atc/app.py")):
            with (
                patch.object(fixture, "git_output", side_effect=[current.encode(), dirty]),
                self.assertRaisesRegex(ValueError, "stale|dirty"),
            ):
                fixture.build(argparse.Namespace(reviewed_head=head))

    @staticmethod
    def source_archive() -> bytes:
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode="w") as tar:
            for name, data in {
                "src/atc/server_main.py": b"reviewed backend",
                "frontend/src/main.ts": b"reviewed frontend",
                "src-tauri/tests/signed_update_acceptance.rs": b"reviewed shell",
                "scripts/build_sidecar.sh": b"reviewed recipe",
                "frontend/tsconfig.tsbuildinfo": b"stale tracked generated cache",
                "frontend/dist/stale.html": b"stale tracked frontend output",
            }.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        return output.getvalue()

    def simulated_build(
        self, root: Path, mutate_source: bool = False, ordinary: bool = False
    ) -> argparse.Namespace:
        args = argparse.Namespace(
            reviewed_head="a" * 40,
            output=root / "build",
            manifest_url="https://stage.example.test/exact.json",
            baseline_version="0.1.1",
            candidate_version="0.1.2",
            build_python=sys.executable,
            signing_identity=None,
            ordinary_apps=ordinary,
        )

        def tool(argv: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
            command = list(map(str, argv))  # type: ignore[call-overload]
            source = args.output / "source"
            stdout = "tool output"
            if command[0] == "bash":
                self.assertFalse((source / "frontend/tsconfig.tsbuildinfo").exists())
                self.assertFalse((source / "frontend/dist/stale.html").exists())
                binary = source / "src-tauri/binaries/atc-server-aarch64-apple-darwin"
                binary.parent.mkdir(parents=True)
                binary.write_bytes(b"fresh reviewed backend")
            if command[:3] == ["npm", "run", "build"]:
                dist = source / "frontend/dist"
                dist.mkdir(parents=True)
                (dist / "index.html").write_bytes(b"fresh reviewed frontend")
            if command[0] == "cargo":
                if mutate_source:
                    (source / "src/atc/server_main.py").write_bytes(b"changed during build")
                binary = source / "src-tauri/target/acceptance"
                binary.parent.mkdir(parents=True, exist_ok=True)
                binary.write_bytes(str(kwargs["env"]).encode())
                stdout = json.dumps(
                    {
                        "reason": "compiler-artifact",
                        "target": {"name": "atc" if ordinary else fixture.TARGET},
                        "executable": str(binary),
                    }
                )
            output = kwargs["stdout"]
            assert isinstance(output, io.TextIOBase)
            output.write(stdout)
            return subprocess.CompletedProcess(command, 0, stdout, "")

        with patch.object(fixture, "command", side_effect=tool) as execute:
            fixture.build(args)
        self.assertFalse(any("codesign" in str(call) for call in execute.call_args_list))
        self.assertEqual(execute.call_count, 7)
        return args

    def test_ordinary_build_uses_normal_binary_and_refuses_fixture_driver(self) -> None:
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(fixture, "reviewed_source", return_value=self.source_archive()),
        ):
            args = self.simulated_build(Path(d), ordinary=True)
            receipt = fixture.validate_build(args.output, args.reviewed_head)
            self.assertEqual(receipt["executable_kind"], "ordinary")
            steps = [s for s in receipt["steps"] if s["name"].endswith("-shell")]
            for step in steps:
                argv = step["argv"]
                self.assertEqual(argv[:4], ["cargo", "build", "--bin", "atc"])
                self.assertNotIn("--test", argv)
                self.assertNotIn(fixture.TARGET, argv)
            args.build_root = args.output
            with self.assertRaisesRegex(ValueError, "manual production UI acceptance"):
                fixture.run_fixture(args)

    def test_actual_controller_build_chain_and_retained_validation(self) -> None:
        # Only external tool execution is simulated. Real extraction, retention,
        # copy/assembly, command recording and validation all run on disk.
        archive = self.source_archive()
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(fixture, "reviewed_source", return_value=archive),
        ):
            args = self.simulated_build(Path(d))
            receipt = fixture.validate_build(args.output, args.reviewed_head)
            self.assertTrue(receipt["origin_complete"])
            self.assertFalse(receipt["signed"])
            self.assertFalse(receipt["complete"])
            self.assertNotEqual(receipt["apps"]["baseline"], receipt["apps"]["candidate"])
            self.assertEqual(receipt["source_inputs"], fixture.archive_inputs(archive))
            with (
                patch.object(fixture, "verify_codesign") as verify,
                patch.object(fixture, "command") as execute,
                self.assertRaisesRegex(ValueError, "signed source-built"),
            ):
                fixture.run_fixture(
                    argparse.Namespace(
                        build_root=args.output,
                        reviewed_head=args.reviewed_head,
                        manifest_url=args.manifest_url,
                    )
                )
            verify.assert_not_called()
            execute.assert_not_called()
            extra = args.output / "source/src/atc/injected.py"
            extra.write_bytes(b"unreviewed addition")
            with self.assertRaisesRegex(ValueError, "source/step identity"):
                fixture.validate_build(args.output, args.reviewed_head)
            extra.unlink()
            steps = receipt["steps"]
            self.assertIn("build_sidecar.sh", str(steps[2]["argv"]))
            self.assertEqual(steps[3]["argv"], ["npm", "ci", "--ignore-scripts"])
            self.assertEqual(steps[4]["argv"], ["npm", "run", "build"])
            self.assertIn("--locked", steps[5]["argv"])
            for path in (
                args.output / "source/src/atc/server_main.py",
                args.output / "source/frontend/dist/index.html",
                args.output / "origin/atc-server",
                args.output / "baseline/ATC.app/Contents/MacOS/atc-server",
                args.output / "logs/sidecar.stdout.log",
                args.output / "steps.json",
            ):
                before = path.read_bytes()
                path.write_bytes(b"stale or changed")
                with self.subTest(path=path), self.assertRaises(ValueError):
                    fixture.validate_build(args.output, args.reviewed_head)
                path.write_bytes(before)
            # Rewriting the claimed input inventory cannot change archived origin.
            path = args.output / "build-result.json"
            receipt["source_inputs"]["src/atc/server_main.py"] = "invented"
            fixture.save_json(path, receipt)
            with self.assertRaisesRegex(ValueError, "source/step identity"):
                fixture.validate_build(args.output, args.reviewed_head)

    def test_source_changed_during_build_never_issues_origin_receipt(self) -> None:
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(fixture, "reviewed_source", return_value=self.source_archive()),
        ):
            root = Path(d)
            with self.assertRaisesRegex(ValueError, "source changed during build"):
                self.simulated_build(root, mutate_source=True)
            self.assertFalse((root / "build/build-result.json").exists())

    def test_nonzero_build_retains_both_streams_but_no_origin_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            args = [
                sys.executable,
                "-S",
                "-c",
                "import sys; print('failed stdout', flush=True); "
                "print('failed stderr', file=sys.stderr, flush=True); sys.exit(7)",
            ]
            with self.assertRaises(subprocess.CalledProcessError) as raised:
                fixture.build_step(root, [], "sidecar", args, root, {})
            self.assertEqual(raised.exception.returncode, 7)
            self.assertEqual((root / "sidecar.stdout.log").read_text(), "failed stdout\n")
            self.assertEqual((root / "sidecar.stderr.log").read_text(), "failed stderr\n")
            steps = json.loads((root / "steps.json").read_text())
            self.assertFalse(steps[0]["complete"])
            self.assertFalse((root / "build-result.json").exists())

    def test_timed_out_build_retains_both_streams_but_no_origin_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            args = [
                sys.executable,
                "-S",
                "-c",
                "import sys, time; print('timeout stdout', flush=True); "
                "print('timeout stderr', file=sys.stderr, flush=True); time.sleep(10)",
            ]
            with (
                patch.object(
                    fixture,
                    "command",
                    side_effect=lambda args, **kw: subprocess.run(
                        args, check=True, **{**kw, "timeout": 1}
                    ),
                ),
                self.assertRaises(subprocess.TimeoutExpired),
            ):
                fixture.build_step(root, [], "sidecar", args, root, {})
            self.assertEqual((root / "sidecar.stdout.log").read_text(), "timeout stdout\n")
            self.assertEqual((root / "sidecar.stderr.log").read_text(), "timeout stderr\n")
            steps = json.loads((root / "steps.json").read_text())
            self.assertFalse(steps[0]["complete"])
            self.assertFalse((root / "build-result.json").exists())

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
