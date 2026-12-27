#!/usr/bin/env python3
"""Explicit nonshipping signed-update acceptance; never rewrites production source.

Build two embedded versions with `build`, have the authorized artifact owner sign
and stage the candidate on trusted HTTPS, then use `run`. No public feed needed.
A successful fixture is NOT production updater or portable restore acceptance.
Build/run currently refuse: donor backend/frontend source-origin evidence is not
retained by the packaging recipes. Bundle hash inventories cannot replace it.
"""

from __future__ import annotations

import argparse
import errno
import fcntl
import hashlib
import json
import os
import plistlib
import re
import select
import shutil
import socket
import sqlite3
import stat
import subprocess
import tarfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import NAMESPACE_URL, uuid5

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

ROOT = Path(__file__).resolve().parents[1]
CONSENT = "--consent-disposable-signed-update"
TARGET = "signed_update_acceptance"
SAFE_PATH = "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"


def snapshot(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def command(args: Sequence[str | Path], **kw: Any) -> subprocess.CompletedProcess[Any]:
    return subprocess.run([str(a) for a in args], check=True, **kw)


def https_url(value: str) -> str:
    u = urllib.parse.urlsplit(value)
    if u.scheme != "https" or not u.hostname or u.username or u.password or u.fragment:
        raise ValueError("credential-free HTTPS URL required")
    return value


class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> urllib.request.Request | None:
        https_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url: str, limit: int) -> bytes:
    opener = urllib.request.build_opener(HTTPSRedirect())
    with opener.open(https_url(url), timeout=60) as response:
        https_url(response.url)
        data = response.read(limit + 1)
    if not isinstance(data, bytes):
        raise ValueError("invalid HTTPS response body")
    if len(data) > limit:
        raise ValueError("staged artifact exceeds acceptance size bound")
    return data


def stable_version(value: str) -> tuple[int, ...]:
    if not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", value):
        raise ValueError("acceptance fixture requires a stable SemVer")
    return tuple(map(int, value.split(".")))


def validate_versions(baseline: str, candidate: str) -> None:
    if not (stable_version(candidate) > stable_version(baseline) >= (0, 1, 0)):
        raise ValueError("candidate must be genuinely newer than stable baseline >=0.1.0")


def image_info(app: Path) -> tuple[Path, str, str]:
    app = app.resolve(strict=True)
    with (app / "Contents/Info.plist").open("rb") as f:
        plist = plistlib.load(f)
    name = plist["CFBundleExecutable"]
    if Path(name).name != name or name in (".", ".."):
        raise ValueError("invalid bundle executable")
    exe = app / "Contents/MacOS" / name
    if exe.is_symlink():
        raise ValueError("bundle executable must be a regular owned image")
    # A normal shipping image ignores unknown CLI arguments and would launch.
    # Prove the nonshipping entrypoint exists BEFORE executing any supplied image.
    data = exe.read_bytes()
    if not all(
        marker in data
        for marker in (
            b"--atc-acceptance-describe",
            b"--initialize-owned-fixture",
            b"acceptance_install",
        )
    ):
        raise ValueError("nonshipping acceptance executable required; no image launched")
    info = json.loads(
        command(
            [exe, "--atc-acceptance-describe"],
            capture_output=True,
            text=True,
            env={"PATH": SAFE_PATH},
            timeout=20,
        ).stdout
    )
    if (
        info.get("nonshipping_acceptance") is not True
        or info["version"] != plist["CFBundleShortVersionString"]
    ):
        raise ValueError("nonshipping target and plist version must agree")
    pinned = json.loads((ROOT / "src-tauri/tauri.conf.json").read_text())["plugins"]["updater"]
    updater = info["updater"]
    if (
        updater.get("pubkey") != pinned["pubkey"]
        or updater.get("requireSignedVersion") is not True
        or updater.get("dangerousInsecureTransportProtocol", False)
    ):
        raise ValueError("pinned signature and secure transport configuration required")
    if len(updater["endpoints"]) != 1:
        raise ValueError("one exact fixture HTTPS endpoint required")
    https_url(updater["endpoints"][0])
    return exe, info["version"], updater["endpoints"][0]


def verify_codesign(app: Path) -> None:
    command(["/usr/bin/codesign", "--verify", "--deep", "--strict", app], capture_output=True)
    detail = command(
        ["/usr/bin/codesign", "--display", "--verbose=4", app], capture_output=True, text=True
    )
    if "Authority=Developer ID Application:" not in detail.stderr or "runtime" not in detail.stderr:
        raise ValueError(
            "Developer-ID hardened-runtime artifacts required; ad-hoc is only a unit gate"
        )


def require_donor_source_provenance() -> None:
    """Refuse exact-source acceptance until packaging retains build origin.

    The existing packaging recipes do not emit a retained sidecar/frontend
    source-origin contract. A fresh inventory, caller-supplied HEAD or signature
    cannot supply that missing evidence. Do not let either entrypoint mint an
    acceptance artifact/receipt from an arbitrary preserved donor meanwhile.
    """
    raise ValueError(
        "donor backend/frontend reviewed-source build provenance unavailable; "
        "exact-source acceptance refused (hash inventories are preservation only)"
    )


def build(a: argparse.Namespace) -> None:
    """Config overlays only: no generated-source guard/TLS substitutions."""
    require_donor_source_provenance()
    https_url(a.manifest_url)
    validate_versions(a.baseline_version, a.candidate_version)
    a.output.mkdir(parents=True, exist_ok=False)
    a.target.mkdir(parents=True, exist_ok=True)
    # The caller dedicates this cache; lock serializes this controller's builds.
    with (a.target / "acceptance-build.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        production_before = snapshot(ROOT / "src-tauri/src")
        donor_before = snapshot(a.donor_app)
        for label, version in [
            ("baseline", a.baseline_version),
            ("candidate", a.candidate_version),
        ]:
            overlay = {
                "version": version,
                "build": {"frontendDist": str(a.frontend_dist.resolve(strict=True))},
                "bundle": {"active": False, "externalBin": []},
                "plugins": {"updater": {"endpoints": [a.manifest_url]}},
            }
            env = {
                k: v
                for k, v in os.environ.items()
                if not k.startswith(("TAURI_SIGNING_", "TAURI_PRIVATE_"))
            }
            env["TAURI_CONFIG"] = json.dumps(overlay)
            with (a.output / f"{label}-build.stderr.log").open("w") as err:
                result = command(
                    [
                        "cargo",
                        "test",
                        "--manifest-path",
                        ROOT / "src-tauri/Cargo.toml",
                        "--locked",
                        "--test",
                        TARGET,
                        "--no-run",
                        "--message-format=json",
                        "--target-dir",
                        a.target,
                    ],
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=err,
                    text=True,
                    timeout=600,
                )
            (a.output / f"{label}-build.jsonl").write_text(result.stdout)
            artifacts = [
                r["executable"]
                for line in result.stdout.splitlines()
                if (r := json.loads(line)).get("reason") == "compiler-artifact"
                and r["target"]["name"] == TARGET
                and r.get("executable")
            ]
            if len(artifacts) != 1:
                raise ValueError("exact acceptance executable not produced")
            app = a.output / label / "ATC.app"
            shutil.copytree(a.donor_app, app)
            with (app / "Contents/Info.plist").open("rb") as f:
                plist = plistlib.load(f)
            exe = app / "Contents/MacOS" / plist["CFBundleExecutable"]
            shutil.copy2(artifacts[0], exe)
            plist.update(CFBundleShortVersionString=version, CFBundleVersion=version)
            with (app / "Contents/Info.plist").open("wb") as f:
                plistlib.dump(plist, f)
            command(
                [
                    "/usr/bin/codesign",
                    "--force",
                    "--deep",
                    "--options",
                    "runtime",
                    "--entitlements",
                    ROOT / "src-tauri/entitlements.plist",
                    "--sign",
                    a.signing_identity,
                    app,
                ],
                capture_output=True,
                timeout=120,
            )
            verify_codesign(app)
            if image_info(app)[1] != version:
                raise ValueError("compiled native version override failed")
            (a.output / f"{label}-provenance.json").write_text(json.dumps(snapshot(app), indent=2))
        archive = a.output / "candidate.tar.gz"
        with tarfile.open(archive, "w:gz") as t:
            t.add(a.output / "candidate/ATC.app", arcname="ATC.app")
        assert snapshot(ROOT / "src-tauri/src") == production_before
        assert snapshot(a.donor_app) == donor_before
    (a.output / "build-result.json").write_text(
        json.dumps(
            {
                "complete": False,
                "versions_built": True,
                "baseline_version": a.baseline_version,
                "candidate_version": a.candidate_version,
                "archive": str(archive),
                "manifest_url": a.manifest_url,
                "source_head": subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
                ).strip(),
                "source_native_hashes": production_before,
                "donor_hashes": donor_before,
                "next": (
                    "authorized owner signs exact candidate.tar.gz with candidate app-version "
                    "and stages HTTPS manifest/payload; then run"
                ),
            },
            indent=2,
        )
    )


def records(root: Path) -> list[dict[str, Any]]:
    p = root / "receipts.jsonl"
    if not p.exists():
        return []
    # A concurrent append may leave only the final line incomplete.
    return [
        json.loads(line) for line in p.read_text().splitlines(keepends=True) if line.endswith("\n")
    ]


def wait_record(
    root: Path, predicate: Callable[[dict[str, Any]], bool], timeout: float = 100, start: int = 0
) -> dict[str, Any]:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        rows = records(root)[start:]
        for row in rows:
            if predicate(row):
                return row
        if any(r["stage"] in ("error", "install_error") for r in rows):
            raise RuntimeError("fixture refused; inspect retained receipts")
        time.sleep(0.2)
    raise TimeoutError("acceptance receipt timeout; retained fixture is not cleaned by signals")


def quit_pid(pid: int) -> None:
    # Exact PID, never a process-name-wide keyboard event or a signal. This uses
    # the ordinary native awaited Quit menu path shared with production.
    command(
        [
            "/usr/bin/osascript",
            "-e",
            (
                'tell application "System Events" to tell '
                f"(first application process whose unix id is {int(pid)}) "
                'to click menu item "Quit ATC" of menu 1 of menu bar item "ATC" of menu bar 1'
            ),
        ],
        capture_output=True,
        timeout=15,
    )


def quit_and_wait(pid: int) -> None:
    # Capture this exact process lifetime before sending its menu action.
    queue = select.kqueue()
    try:
        queue.control(
            [
                select.kevent(
                    int(pid),
                    filter=select.KQ_FILTER_PROC,
                    flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                    fflags=select.KQ_NOTE_EXIT,
                )
            ],
            0,
        )
        quit_pid(pid)
        if not queue.control(None, 1, 35):
            raise TimeoutError("normal Quit did not exit exact shell lifetime")
    finally:
        queue.close()


def tmux_socket_paths(directory: Path) -> Iterator[Path]:
    # scandir/stat failures must propagate, unlike glob's best-effort traversal.
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.is_symlink():
                raise ValueError("unexpected symlink in private tmux directory")
            if entry.is_dir(follow_symlinks=False):
                yield from tmux_socket_paths(Path(entry.path))
            elif stat.S_ISSOCK(entry.stat(follow_symlinks=False).st_mode):
                yield Path(entry.path)


def tmux_servers(root: Path) -> list[str]:
    """Observe server sockets, including servers kept alive without sessions.

    Only kernel connection refusal proves a retained socket has no listener.
    Session-list failures, timeouts and permission errors cannot prove closure.
    Never send tmux commands that might start a server during cleanup inspection.
    """
    live = []
    for path in tmux_socket_paths(root / "tmux"):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
            probe.settimeout(5)
            try:
                probe.connect(str(path))
            except OSError as error:
                if error.errno != errno.ECONNREFUSED:
                    raise RuntimeError(f"tmux socket inspection incomplete: {path}") from error
            else:
                live.append(str(path))
    return live


class LeaseSampler:
    def __init__(self, root: Path) -> None:
        self.root, self.stop = root, threading.Event()
        self.samples, self.gaps = 0, 0
        self.errors: list[str] = []
        self.thread = threading.Thread(target=self.sample, daemon=True)

    def sample(self) -> None:
        while not self.stop.is_set():
            try:
                self.samples += 1
                self.gaps += int(lease_available(self.root))
            except (OSError, ValueError) as error:
                self.errors.append(type(error).__name__)
            self.stop.wait(0.005)

    def finish(self) -> dict[str, Any]:
        self.stop.set()
        self.thread.join(timeout=2)
        if self.thread.is_alive() or not self.samples or self.gaps or self.errors:
            raise AssertionError("home lease observation gap or uncertainty")
        return {"samples": self.samples, "observed_gaps": self.gaps, "errors": self.errors}


def process_rows(root: Path) -> list[str]:
    result = command(["/bin/ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True)
    return [line.strip() for line in result.stdout.splitlines() if str(root) in line]


def listener(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def lease_available(root: Path) -> bool:
    p = root / ".atc-backend-home.lock"
    if not p.is_file():
        raise ValueError("canonical home lease evidence missing")
    with p.open("r+") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        fcntl.flock(f, fcntl.LOCK_UN)
        return True


def run_fixture(a: argparse.Namespace) -> None:
    require_donor_source_provenance()
    for app in (a.baseline_app, a.candidate_app):
        verify_codesign(app)
    baseline_exe, baseline_version, baseline_feed = image_info(a.baseline_app)
    candidate_exe, candidate_version, candidate_feed = image_info(a.candidate_app)
    if (
        baseline_feed != a.manifest_url
        or candidate_feed != a.manifest_url
        or baseline_exe.name != candidate_exe.name
    ):
        raise ValueError("both images must embed this exact fixture manifest and executable name")
    validate_versions(baseline_version, candidate_version)
    production_before = snapshot(ROOT / "src-tauri/src")
    inputs_before = [
        (a.baseline_app, snapshot(a.baseline_app)),
        (a.candidate_app, snapshot(a.candidate_app)),
    ]
    for app, provenance in [
        (a.baseline_app, a.baseline_provenance),
        (a.candidate_app, a.candidate_provenance),
    ]:
        if snapshot(app) != json.loads(provenance.read_text()):
            raise ValueError("artifact provenance mismatch")
    manifest = json.loads(fetch(a.manifest_url, 1024 * 1024))
    if manifest["version"] != candidate_version:
        raise ValueError("manifest must match genuine candidate embedded version")
    platform = manifest["platforms"][a.platform]
    if not platform.get("signature", "").strip():
        raise ValueError("signed candidate required")
    if (
        hashlib.sha256(fetch(platform["url"], 128 * 1024 * 1024)).digest()
        != hashlib.sha256(a.candidate_archive.read_bytes()).digest()
    ):
        raise ValueError("HTTPS bytes must equal exact authorized local signed archive")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    init: list[str | Path] = [baseline_exe, "--initialize-owned-fixture", str(port), CONSENT]
    if a.rollback:
        init.append("--reject-installed-probe")
    root = Path(command(init, capture_output=True, text=True, timeout=20).stdout.strip())
    if root.parent != Path("/private/tmp") or not root.name.startswith("atc-signed-acceptance-"):
        raise ValueError("native-owned root required")
    a.output.mkdir(parents=True, exist_ok=False)
    result: dict[str, Any] = {
        "complete": False,
        "root": str(root),
        "port": port,
        "baseline_version": baseline_version,
        "candidate_version": candidate_version,
        "rollback_injection": "test-only installed image probe rejection" if a.rollback else None,
    }

    def save() -> None:
        (a.output / "result.json").write_text(json.dumps(result, indent=2))

    save()
    with (root / "driver.lock").open("x+") as lock, (a.output / "native.log").open("w") as log:
        os.chmod(root / "driver.lock", 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        installed = root / "installed/ATC.app"
        shutil.copytree(a.baseline_app, installed)
        exe = installed / "Contents/MacOS" / baseline_exe.name
        home = root / "home"
        safe_config = {
            "tower": {"enabled": False, "auto_start": False},
            "qa_loop": {"enabled": False},
            "heartbeat": {"enabled": False},
            "backup": {"auto_backup_enabled": False},
            "token_tracker": {"codex_enabled": False},
            "database": {"path": "atc.db"},
        }
        (home / "config.yaml").write_text(json.dumps(safe_config))
        (home / "retained-byte-sentinel").write_bytes(bytes(range(256)) * 4)
        retained = {n: (home / n).read_bytes() for n in ("config.yaml", "retained-byte-sentinel")}
        env = {
            "PATH": SAFE_PATH,
            "HOME": str(home),
            "ATC_HOME": str(home),
            "ATC_SERVER_PORT": str(port),
            "TMUX_TMPDIR": str(root / "tmux"),
        }
        old = subprocess.Popen(
            [str(exe), CONSENT], cwd="/", env=env, stdout=log, stderr=subprocess.STDOUT
        )
        result["old_pid"] = old.pid
        save()
        sampler = None
        try:
            baseline = wait_record(root, lambda r: r["stage"] == "ready" and r["pid"] == old.pid)
            result["baseline"] = baseline
            assert baseline["version"] == baseline_version
            assert baseline["value"]["generation"] == 1
            assert baseline["value"]["identity"]["instance_id"] == str(
                uuid5(NAMESPACE_URL, home.as_uri())
            )
            assert baseline["value"]["backend_pid"] is not None
            sampler = LeaseSampler(root)
            sampler.thread.start()
            lease = (root / ".atc-backend-home.lock").stat()
            (root / "controller-ready").write_text("controller sampling lease before commit\n")
            os.chmod(root / "controller-ready", 0o600)
            if a.rollback:
                terminal = wait_record(root, lambda r: r["stage"] == "install_error")
                status = terminal["value"]["status"]
                assert (
                    status["generation"] == 3
                    and terminal["value"]["reason"] == "installed_bundle_check_failed"
                )
                assert snapshot(installed) == snapshot(a.baseline_app)
                current_pid = old.pid
            else:
                terminal = wait_record(
                    root,
                    lambda r: (
                        r["stage"] == "ready"
                        and r["pid"] != old.pid
                        and r["version"] == candidate_version
                    ),
                )
                status = terminal["value"]
                assert old.wait(timeout=10) == 0
                assert status["generation"] == 2 and status["pending"] is False
                assert (
                    status["identity"]["instance_id"]
                    == baseline["value"]["identity"]["instance_id"]
                )
                assert (
                    status["identity"]["generation"] != baseline["value"]["identity"]["generation"]
                )
                assert status["backend_pid"] != baseline["value"]["backend_pid"]
                assert snapshot(installed) == snapshot(a.candidate_app)
                ready = json.loads((home / ".atc/installed-shell-2-accepted.json").read_text())
                assert ready["agents_paused"] is True and ready["ui_ready"] is True
                assert ready["identity"] == [
                    status["identity"]["instance_id"],
                    status["identity"]["generation"],
                ]
                current_pid = terminal["pid"]
            result["terminal"] = terminal
            result["lease_observation"] = sampler.finish()
            sampler = None
            final_lease = (root / ".atc-backend-home.lock").stat()
            assert (lease.st_dev, lease.st_ino) == (final_lease.st_dev, final_lease.st_ino)
            if not a.rollback:
                c = ready["continuation"]
                assert c["lease_device"] == lease.st_dev and c["lease_inode"] == lease.st_ino
            assert not lease_available(root), "new/rollback shell must continuously own home"
            assert all((home / n).read_bytes() == data for n, data in retained.items())
            assert not (home / ".atc/maintenance-intent.json").exists()
            with sqlite3.connect(f"file:{home / 'atc.db'}?mode=ro", uri=True) as db:
                assert db.execute("SELECT count(*) FROM sessions").fetchone()[0] == 0
                assert db.execute("SELECT count(*) FROM provider_helper_runs").fetchone()[0] == 0
            quit_and_wait(current_pid)
            if a.rollback:
                assert old.wait(timeout=5) == 0
            end = time.monotonic() + 35
            while process_rows(root) and time.monotonic() < end:
                time.sleep(0.2)
            assert (
                not process_rows(root)
                and not listener(port)
                and lease_available(root)
                and not tmux_servers(root)
            )
            if old.poll() is None:
                assert old.wait(timeout=5) == 0
            # Separate cold ordinary startup; no old webview receipt assumption.
            restart_start = len(records(root))
            restart = subprocess.Popen(
                [str(exe), "--observe-disposable", CONSENT],
                cwd="/",
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            restarted = wait_record(
                root,
                lambda r: r["stage"] == "ready" and r["pid"] == restart.pid,
                start=restart_start,
            )
            assert restarted["version"] == (baseline_version if a.rollback else candidate_version)
            assert all((home / n).read_bytes() == data for n, data in retained.items())
            quit_and_wait(restart.pid)
            assert restart.wait(timeout=35) == 0
            end = time.monotonic() + 10
            while process_rows(root) and time.monotonic() < end:
                time.sleep(0.2)
            result.update(
                receipts=records(root),
                normal_restart=restarted,
                owned_processes_remaining=process_rows(root),
                listener_remaining=listener(port),
                lease_released=lease_available(root),
                tmux_servers_remaining=tmux_servers(root),
            )
            assert (
                not result["owned_processes_remaining"]
                and not result["listener_remaining"]
                and result["lease_released"]
                and not result["tmux_servers_remaining"]
            )
            for stage in ("production_guard_rejected", "confirmation_rejected", "stale_rejected"):
                assert any(r["stage"] == stage for r in result["receipts"])
            result["complete"] = True
        finally:
            # Uncertainty is retained for the owner; never kill an unowned PID or
            # claim timeout cleanup. Normal exact-PID Quit is the only stop path.
            if sampler is not None:
                sampler.stop.set()
                sampler.thread.join(timeout=2)
                result["lease_observation_incomplete"] = {
                    "samples": sampler.samples,
                    "gaps": sampler.gaps,
                    "errors": sampler.errors,
                }
            result["receipts"] = records(root)
            result["old_exit"] = old.poll()
            result["source_unchanged"] = snapshot(ROOT / "src-tauri/src") == production_before
            result["input_artifacts_unchanged"] = all(
                snapshot(app) == before for app, before in inputs_before
            )
            result["complete"] = bool(
                result["complete"]
                and result["source_unchanged"]
                and result["input_artifacts_unchanged"]
            )
            save()
    # Retain evidence/root even on success; no deletion while custody is uncertain.
    assert result["complete"]


def main() -> None:
    if not __debug__:
        raise RuntimeError("acceptance requires enabled assertions; do not run Python with -O")
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    b = sub.add_parser("build")
    b.add_argument("--donor-app", type=Path, required=True)
    b.add_argument("--frontend-dist", type=Path, required=True)
    b.add_argument("--target", type=Path, required=True)
    b.add_argument("--signing-identity", required=True)
    b.add_argument("--baseline-version", default="0.1.1")
    b.add_argument("--candidate-version", default="0.1.2")
    r = sub.add_parser("run")
    for arg in (
        "baseline-app",
        "candidate-app",
        "baseline-provenance",
        "candidate-provenance",
        "candidate-archive",
    ):
        r.add_argument("--" + arg, type=Path, required=True)
    r.add_argument("--platform", default="darwin-aarch64")
    r.add_argument("--rollback", action="store_true")
    r.add_argument("--consent-disposable-signed-update", action="store_true", required=True)
    for parser in (b, r):
        parser.add_argument("--manifest-url", type=https_url, required=True)
        parser.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    if a.action == "build":
        build(a)
    else:
        run_fixture(a)


if __name__ == "__main__":
    main()
