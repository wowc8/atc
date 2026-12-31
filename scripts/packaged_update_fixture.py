#!/usr/bin/env python3
"""Explicit nonshipping signed-update acceptance; never rewrites production source.

Build two embedded versions with `build`, have the authorized artifact owner sign
and stage the candidate on trusted HTTPS, then use `run`. No public feed needed.
A successful fixture is NOT production updater or portable restore acceptance.
Build retains exact reviewed Git inputs and invokes the existing sidecar/frontend
recipes before compiling each acceptance shell. Unsigned by default; no app launch.
"""

from __future__ import annotations

import argparse
import errno
import fcntl
import hashlib
import io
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
import sys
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
GENERATED_DIRS = {
    "frontend/node_modules",
    "frontend/dist",
    "src-tauri/target",
    "src-tauri/gen",
    "src-tauri/binaries",
    "build",
}
GENERATED_FILES = {"frontend/tsconfig.tsbuildinfo"}


def snapshot(root: Path) -> dict[str, str]:
    if any(p.is_symlink() for p in root.rglob("*")):
        raise ValueError("symlink in retained inputs/artifacts refused")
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


def git_output(*args: str) -> bytes:
    output = command(["git", *args], cwd=ROOT, capture_output=True).stdout
    if not isinstance(output, bytes):
        raise ValueError("invalid Git output")
    return output


def reviewed_source(head: str) -> bytes:
    """Only committed, explicitly reviewed inputs; local dirt cannot enter builds."""
    if (
        not re.fullmatch(r"[0-9a-f]{40}", head)
        or git_output("rev-parse", "HEAD").decode().strip() != head
    ):
        raise ValueError("exact current reviewed HEAD required; stale source refused")
    if git_output("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("tracked checkout is dirty; commit and independently review first")
    # Untracked/ignored working files are never copied. Git archive is the sole
    # source, including recipes, locks, backend, frontend and integration target.
    return git_output("archive", "--format=tar", head)


def archive_inputs(archive: bytes) -> dict[str, str]:
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        result = {}
        for member in tar.getmembers():
            if member.isdir():
                continue
            if (
                not member.isfile()
                or Path(member.name).is_absolute()
                or ".." in Path(member.name).parts
            ):
                raise ValueError("reviewed archive contains unsupported source entry")
            if member.name in GENERATED_FILES or any(
                member.name.startswith(name + "/") for name in GENERATED_DIRS
            ):
                continue
            stream = tar.extractfile(member)
            if stream is None:
                raise ValueError("source entry unavailable")
            result[member.name] = hashlib.sha256(stream.read()).hexdigest()
        return result


def input_snapshot(source: Path) -> dict[str, str]:
    excluded = GENERATED_DIRS
    result = {}
    for directory, dirs, files in os.walk(source, followlinks=False):
        base = Path(directory)
        if any(
            (base / d).is_symlink()
            for d in dirs
            if str((base / d).relative_to(source)) not in excluded
        ):
            raise ValueError("source directory symlink refused")
        dirs[:] = [
            d
            for d in dirs
            if str((base / d).relative_to(source)) not in excluded and d != "__pycache__"
        ]
        for name in files:
            path = base / name
            if name.endswith(".pyc") or str(path.relative_to(source)) in GENERATED_FILES:
                continue
            if path.is_symlink():
                raise ValueError("source symlink refused")
            result[str(path.relative_to(source))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def save_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n")


def build_step(
    root: Path,
    steps: list[dict[str, Any]],
    name: str,
    args: Sequence[str | Path],
    cwd: Path,
    env: dict[str, str],
) -> str:
    """Persist the invocation BEFORE executing; failed builds cannot be complete."""
    step = {
        "name": name,
        "argv": list(map(str, args)),
        "cwd": str(cwd),
        "env": env,
        "complete": False,
    }
    steps.append(step)
    save_json(root / "steps.json", steps)
    stdout = root / f"{name}.stdout.log"
    with stdout.open("w") as out, (root / f"{name}.stderr.log").open("w") as err:
        command(args, cwd=cwd, env=env, stdout=out, stderr=err, text=True, timeout=900)
    result = stdout.read_text()
    step["complete"] = True
    save_json(root / "steps.json", steps)
    return result


def validate_build(root: Path, head: str) -> dict[str, Any]:
    """Validate retained origin chain before codesign, describe or donor use.

    This is a local build custody record, not a cryptographic build attestation.
    Trust includes this reviewed controller, tools and exclusive writable build
    root. A hash inventory on an externally supplied donor is never admitted.
    """
    archive = reviewed_source(head)
    if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise ValueError("private owned build root required")
    try:
        receipt = json.loads((root / "build-result.json").read_text())
        steps = json.loads((root / "steps.json").read_text())
        if (
            receipt["schema"] != 1
            or receipt["source_head"] != head
            or receipt["origin_complete"] is not True
            or receipt["archive_sha256"] != hashlib.sha256(archive).hexdigest()
            or (root / "source.tar").read_bytes() != archive
            or receipt["source_inputs"] != archive_inputs(archive)
            or input_snapshot(root / "source") != receipt["source_inputs"]
            or snapshot(root / "source/frontend/dist") != receipt["frontend"]
            or snapshot(root / "origin") != receipt["origin_artifacts"]
            or hashlib.sha256((root / "candidate.tar.gz").read_bytes()).hexdigest()
            != receipt["candidate_archive_sha256"]
            or steps != receipt["steps"]
            or not all(step["complete"] is True for step in steps)
            or [step["name"] for step in steps if not step["name"].startswith("sign-")]
            != [
                "python-packages",
                "tools",
                "sidecar",
                "frontend-deps",
                "frontend",
                "baseline-shell",
                "candidate-shell",
            ]
        ):
            raise ValueError("retained build source/step identity mismatch")
        kind = receipt.get("executable_kind", "acceptance")
        if kind not in ("ordinary", "acceptance"):
            raise ValueError("unknown executable kind")
        for step in steps:
            if step["name"] in ("baseline-shell", "candidate-shell"):
                _, expected = shell_build_command(root / "source", ordinary=kind == "ordinary")
                if step["argv"] != [str(value) for value in expected]:
                    raise ValueError("selected executable build command mismatch")
        for label in ("baseline", "candidate"):
            app = root / label / "ATC.app"
            if not receipt["signed"]:
                for origin, name in ((f"{label}-shell", "atc"), ("atc-server", "atc-server")):
                    if (root / "origin" / origin).read_bytes() != (
                        app / "Contents/MacOS" / name
                    ).read_bytes():
                        raise ValueError("assembled image differs from invoked build output")
            if snapshot(app) != receipt["apps"][label]:
                raise ValueError("built artifact identity mismatch")
            if (
                json.loads((root / f"{label}-provenance.json").read_text())
                != receipt["apps"][label]
            ):
                raise ValueError("artifact inventory mismatch")
        if snapshot(root / "logs") != receipt["logs"]:
            raise ValueError("build invocation logs mismatch")
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise ValueError("retained reviewed-source build provenance unavailable") from error
    return dict(receipt)


def shell_build_command(source: Path, *, ordinary: bool) -> tuple[str, list[str | Path]]:
    """Select the real shipping entry point explicitly; never patch its source."""
    target = "atc" if ordinary else TARGET
    mode = ["build", "--bin", target] if ordinary else ["test", "--test", target, "--no-run"]
    return target, [
        "cargo",
        *mode,
        "--manifest-path",
        source / "src-tauri/Cargo.toml",
        "--locked",
        "--message-format=json",
        "--target-dir",
        source / "src-tauri/target",
    ]


def build(a: argparse.Namespace) -> None:
    """Build source-owned sidecar/frontend/shells; no arbitrary donor intake."""
    archive = reviewed_source(a.reviewed_head)
    https_url(a.manifest_url)
    validate_versions(a.baseline_version, a.candidate_version)
    a.output = a.output.resolve()
    a.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    source = a.output / "source"
    source.mkdir()
    (a.output / "source.tar").write_bytes(archive)
    with tarfile.open(a.output / "source.tar") as tar:
        # Git archive has no filesystem inputs; reject links rather than follow.
        if any(not (m.isfile() or m.isdir()) for m in tar.getmembers()):
            raise ValueError("reviewed archive must contain only regular files/directories")
        tar.extractall(source, filter="data")
    # The archive remains byte-exact, including any tracked generated cache.
    # No archived output may seed this build (tsbuildinfo is historically tracked).
    for name in GENERATED_DIRS:
        generated = source / name
        if generated.exists():
            shutil.rmtree(generated)
    for name in GENERATED_FILES:
        (source / name).unlink(missing_ok=True)
    before = archive_inputs(archive)
    if input_snapshot(source) != before:
        raise ValueError("archive inputs do not match extracted checkout")
    (a.output / "origin").mkdir()
    steps: list[dict[str, Any]] = []
    # Do not inherit signing credentials, Python import overrides, Cargo flags or
    # Tauri configuration. HOME is needed by established tool/cache discovery.
    env = {
        "PATH": os.environ.get("PATH", SAFE_PATH),
        "HOME": os.environ["HOME"],
        "ATC_BUILD_PYTHON": os.path.abspath(a.build_python),
    }

    def invoke(
        name: str, args: Sequence[str | Path], cwd: Path = source, child: dict[str, str] = env
    ) -> str:
        return build_step(a.output, steps, name, args, cwd, child)

    invoke("python-packages", [env["ATC_BUILD_PYTHON"], "-m", "pip", "freeze", "--all"])
    tool_code = (
        "import json, subprocess, sys, PyInstaller; "
        "print(json.dumps({'python':sys.version, 'pyinstaller':PyInstaller.__version__, "
        "'tools':{name:subprocess.check_output(args,text=True) for name,args in "
        "[('rustc',['rustc','-vV']),('cargo',['cargo','-Vv']),"
        "('node',['node','--version']),('npm',['npm','--version'])]}}))"
    )
    invoke("tools", [env["ATC_BUILD_PYTHON"], "-c", tool_code])
    tool_inputs = {}
    for name in ("bash", "cargo", "rustc", "node", "npm"):
        selected = shutil.which(name, path=env["PATH"])
        if not selected:
            raise ValueError(f"required build tool unavailable: {name}")
        tool_inputs[name] = {
            "path": selected,
            "sha256": hashlib.sha256(Path(selected).read_bytes()).hexdigest(),
        }
    tool_inputs["python"] = {
        "path": env["ATC_BUILD_PYTHON"],
        "sha256": hashlib.sha256(Path(env["ATC_BUILD_PYTHON"]).read_bytes()).hexdigest(),
    }
    save_json(a.output / "origin/tool-inputs.json", tool_inputs)
    invoke("sidecar", ["bash", source / "scripts/build_sidecar.sh"])
    sidecars = list((source / "src-tauri/binaries").glob("atc-server-*"))
    if len(sidecars) != 1:
        raise ValueError("exact fresh native sidecar required")
    shutil.copy2(sidecars[0], a.output / "origin/atc-server")
    invoke("frontend-deps", ["npm", "ci", "--ignore-scripts"], source / "frontend")
    invoke("frontend", ["npm", "run", "build"], source / "frontend")
    frontend = snapshot(source / "frontend/dist")
    if not frontend or "index.html" not in frontend:
        raise ValueError("fresh frontend build missing")
    for label, version in [("baseline", a.baseline_version), ("candidate", a.candidate_version)]:
        overlay = {
            "version": version,
            "build": {"frontendDist": str(source / "frontend/dist")},
            "bundle": {"active": False, "externalBin": []},
            "plugins": {"updater": {"endpoints": [a.manifest_url]}},
        }
        child = {**env, "TAURI_CONFIG": json.dumps(overlay)}
        target, argv = shell_build_command(source, ordinary=getattr(a, "ordinary_apps", False))
        output = invoke(f"{label}-shell", argv, child=child)
        artifacts = [
            r["executable"]
            for line in output.splitlines()
            if (r := json.loads(line)).get("reason") == "compiler-artifact"
            and r["target"]["name"] == target
            and r.get("executable")
        ]
        if len(artifacts) != 1:
            raise ValueError("exact fresh selected executable required")
        retained = a.output / f"origin/{label}-shell"
        shutil.copy2(artifacts[0], retained)
        app = a.output / label / "ATC.app"
        macos = app / "Contents/MacOS"
        macos.mkdir(parents=True)
        shutil.copy2(retained, macos / "atc")
        shutil.copy2(a.output / "origin/atc-server", macos / "atc-server")
        with (app / "Contents/Info.plist").open("wb") as stream:
            plistlib.dump(
                {
                    "CFBundleExecutable": "atc",
                    "CFBundleName": "ATC",
                    "CFBundleIdentifier": "com.atc.dev",
                    "CFBundlePackageType": "APPL",
                    "CFBundleShortVersionString": version,
                    "CFBundleVersion": version,
                },
                stream,
            )
    if input_snapshot(source) != before or reviewed_source(a.reviewed_head) != archive:
        raise ValueError("source changed during build; no origin receipt issued")
    # Optional only after independent review/authorization. Unsigned preparation
    # never invokes codesign or any compiled image, including describe.
    if a.signing_identity:
        for label in ("baseline", "candidate"):
            invoke(
                f"sign-{label}",
                [
                    "/usr/bin/codesign",
                    "--force",
                    "--deep",
                    "--options",
                    "runtime",
                    "--entitlements",
                    source / "src-tauri/entitlements.plist",
                    "--sign",
                    a.signing_identity,
                    a.output / label / "ATC.app",
                ],
            )
            verify_codesign(a.output / label / "ATC.app")
    apps = {label: snapshot(a.output / label / "ATC.app") for label in ("baseline", "candidate")}
    for label in apps:
        save_json(a.output / f"{label}-provenance.json", apps[label])
    logs = a.output / "logs"
    logs.mkdir()
    for log in a.output.glob("*.log"):
        log.rename(logs / log.name)
    candidate_archive = a.output / "candidate.tar.gz"
    with tarfile.open(candidate_archive, "w:gz") as tar:
        tar.add(a.output / "candidate/ATC.app", arcname="ATC.app")
    save_json(
        a.output / "build-result.json",
        {
            "schema": 1,
            "executable_kind": "ordinary" if getattr(a, "ordinary_apps", False) else "acceptance",
            "complete": False,
            "origin_complete": True,
            "source_head": a.reviewed_head,
            "archive_sha256": hashlib.sha256(archive).hexdigest(),
            "source_inputs": before,
            "frontend": frontend,
            "origin_artifacts": snapshot(a.output / "origin"),
            "steps": steps,
            "logs": snapshot(logs),
            "apps": apps,
            "signed": bool(a.signing_identity),
            "manifest_url": a.manifest_url,
            "candidate_archive_sha256": hashlib.sha256(candidate_archive.read_bytes()).hexdigest(),
            "next": "independent review; authorized signed build and exact HTTPS staging; run",
        },
    )
    validate_build(a.output, a.reviewed_head)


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


def quit_pid(pid: int) -> subprocess.CompletedProcess[Any]:
    # Exact PID, never a process-name-wide keyboard event or a signal. This uses
    # the ordinary native awaited Quit menu path shared with production.
    return command(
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


def quit_and_wait(
    pid: int, diagnostic: dict[str, Any] | None = None, *, wait_seconds: int = 35
) -> None:
    if type(wait_seconds) is not int or not 35 <= wait_seconds <= 300:
        raise ValueError("ordinary Quit wait must be an integer from 35 to 300 seconds")
    # Capture this exact process lifetime before sending its menu action.
    if diagnostic is None:
        diagnostic = {}
    diagnostic.update(
        pid=int(pid),
        phase="register_exit",
        started_ns=time.time_ns(),
        complete=False,
        wait_seconds=wait_seconds,
    )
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
        diagnostic["phase"] = "menu_command"
        try:
            output = quit_pid(pid)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            # Preserve bytes exactly (hex is lossless even for non-UTF8 output).
            diagnostic.update(
                command_error=type(exc).__name__,
                command_returncode=getattr(exc, "returncode", None),
                command_stdout_hex=(exc.stdout or b"").hex(),
                command_stderr_hex=(exc.stderr or b"").hex(),
            )
            try:
                # No retry or extra wait. An exit here never makes failed AX Quit pass.
                diagnostic["exit_events_after_command_error"] = [
                    {"ident": e.ident, "filter": e.filter, "fflags": e.fflags}
                    for e in queue.control(None, 1, 0)
                ]
            except OSError as observation_error:
                diagnostic["exit_observation_errno"] = observation_error.errno
            raise
        diagnostic.update(
            command_returncode=output.returncode,
            command_stdout_hex=(output.stdout or b"").hex(),
            command_stderr_hex=(output.stderr or b"").hex(),
            phase="wait_exit",
        )
        # The operator handles any ordinary consent UI. Never click a choice or
        # infer leave-work-running authorization from this observation timeout.
        if not queue.control(None, 1, wait_seconds):
            raise TimeoutError("normal Quit did not exit exact shell lifetime")
        diagnostic.update(phase="exited", complete=True)
    finally:
        diagnostic["finished_ns"] = time.time_ns()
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


def terminal_inventory(root: Path, previous: dict[str, str] | None = None) -> dict[str, str]:
    """Read-only, fail-closed inventory of attributable private terminal resources.

    -N forbids starting a tmux server. Birth/UID/argv and socket inode distinguish
    reused identities. Unknown or sessionless live servers cannot be exempted.
    This is fixture observation, never provider continuation or cleanup authority.
    """
    live = tmux_servers(root)
    if not live and not previous:
        return {}
    output = command(
        ["/bin/ps", "-axo", "pid=,ppid=,uid=,lstart=,command="],
        capture_output=True,
        text=True,
        timeout=10,
    ).stdout
    processes: dict[int, tuple[int, int, str]] = {}
    for line in output.splitlines():
        fields = line.split(None, 8)
        if len(fields) != 9:
            raise ValueError("terminal process inspection incomplete")
        pid, parent, uid = map(int, fields[:3])
        processes[pid] = (parent, uid, " ".join(fields[3:]))
    inventory: dict[str, str] = {}
    for path in live:
        socket_before = Path(path).stat()
        if socket_before.st_uid != os.getuid():
            raise ValueError("unattributed terminal socket")

        def query(*args: str, socket_path: str = path) -> str:
            return command(
                ["tmux", "-N", "-S", socket_path, *args],
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout.strip()

        for name, expected in (
            ("ATC_HOME", str(root / "home")),
            ("TMUX_TMPDIR", str(root / "tmux")),
        ):
            if query("show-environment", "-g", name) != f"{name}={expected}":
                raise ValueError("unattributed terminal server environment")
        panes = query(
            "list-panes",
            "-a",
            "-F",
            "#{pid}\t#{session_id}\t#{window_id}\t#{pane_id}\t#{pane_pid}",
        ).splitlines()
        if not panes:
            raise ValueError("live terminal server without attributable panes")
        server_ids = set()
        pane_pids = set()
        for line in panes:
            server, session, window, pane, pane_pid = line.split("\t")
            server_pid, shell_pid = int(server), int(pane_pid)
            server_ids.add(server_pid)
            pane_pids.add(shell_pid)
            inventory[f"pane:{path}:{pane}"] = json.dumps([server_pid, session, window, shell_pid])
        if len(server_ids) != 1:
            raise ValueError("ambiguous terminal server identity")
        server_pid = server_ids.pop()
        owned = {server_pid}
        while True:
            descendants = {pid for pid, (parent, _, _) in processes.items() if parent in owned}
            expanded = owned | descendants
            if expanded == owned:
                break
            owned = expanded
        if not pane_pids <= owned:
            raise ValueError("terminal pane ancestry unavailable")
        for pid in sorted(owned):
            if pid not in processes or processes[pid][1] != os.getuid():
                raise ValueError("terminal process identity unavailable")
            parent, uid, birth_command = processes[pid]
            # The server may naturally reparent when the app exits.
            inventory[f"process:{path}:{pid}"] = json.dumps(
                [None if pid == server_pid else parent, uid, birth_command]
            )
        socket_after = Path(path).stat()

        def identity(value: os.stat_result) -> tuple[int, int, int]:
            return value.st_dev, value.st_ino, value.st_uid

        if identity(socket_before) != identity(socket_after):
            raise ValueError("terminal socket changed during inventory")
        inventory[f"socket:{path}"] = json.dumps([*identity(socket_after), server_pid])
    # A pane/command can survive its server and reparent. Reinspect every
    # previously attributed PID even when all sockets disappeared; also include
    # its current descendants. A reused PID is a changed identity, never closure.
    for key in previous or {}:
        if not key.startswith("process:"):
            continue
        prefix, pid_text = key.rsplit(":", 1)
        pid = int(pid_text)
        survivors = {pid} if pid in processes else set()
        while True:
            expanded = survivors | {
                child for child, (parent, _, _) in processes.items() if parent in survivors
            }
            if expanded == survivors:
                break
            survivors = expanded
        for child in survivors:
            parent, uid, birth_command = processes[child]
            original = json.loads((previous or {}).get(f"{prefix}:{child}", "[]"))
            inventory[f"{prefix}:{child}"] = json.dumps(
                [None if original and original[0] is None else parent, uid, birth_command]
            )
    if sorted(tmux_servers(root)) != sorted(live):
        raise ValueError("terminal servers changed during inventory")
    return inventory


def classify_terminal_retention(
    before: dict[str, str], after: dict[str, str], *, explicit: bool
) -> dict[str, str]:
    if not explicit:
        assert not before, "ordinary Quit requires empty terminal precondition"
    assert all(before.get(key) == value for key, value in after.items()), (
        "new or changed terminal resource after ordinary Quit"
    )
    return after


def unclassified_process_rows(rows: list[str], retained: dict[str, str]) -> list[str]:
    """Exempt only PIDs whose unchanged terminal identities were inventoried."""
    terminal_pids = {int(key.rsplit(":", 1)[1]) for key in retained if key.startswith("process:")}
    return [row for row in rows if int(row.split(None, 1)[0]) not in terminal_pids]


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


def rollback_status(
    terminal: dict[str, Any], diagnostic: dict[str, Any], baseline: dict[str, Any]
) -> dict[str, Any]:
    """Validate the separate diagnostic receipt; absence never means rollback passed."""
    try:
        status = diagnostic["value"]["status"]
        if not isinstance(status, dict):
            raise ValueError("rollback status receipt missing or invalid")
        before = baseline["value"]
        generation = status["identity"]["generation"]
        backend = status["backend_pid"]
        valid = (
            terminal["stage"] == "install_error"
            and terminal["value"]["reason"] == "installed_bundle_check_failed"
            and diagnostic["stage"] == "install_error_status"
            and terminal["pid"] == diagnostic["pid"] == baseline["pid"] == status["pid"]
            and terminal["version"] == diagnostic["version"] == baseline["version"]
            and status["version"] == baseline["version"]
            and type(status["generation"]) is int
            and status["generation"] == 3
            and status["pending"] is False
            and status["controller_ready"] is True
            and status["identity"]["instance_id"] == before["identity"]["instance_id"]
            and isinstance(generation, str)
            and bool(generation)
            and generation != before["identity"]["generation"]
            and type(backend) is int
            and backend > 0
            and backend != before["backend_pid"]
        )
        if not valid:
            raise ValueError("rollback status receipt invalid or mismatched")
    except (KeyError, TypeError) as error:
        raise ValueError("rollback status receipt missing, invalid or mismatched") from error
    return status


def run_fixture(a: argparse.Namespace) -> None:
    receipt = validate_build(a.build_root.resolve(strict=True), a.reviewed_head)
    if receipt.get("executable_kind", "acceptance") != "acceptance":
        raise ValueError(
            "ordinary apps require manual production UI acceptance; no fixture injection"
        )
    if not receipt["signed"] or receipt["manifest_url"] != a.manifest_url:
        raise ValueError("signed source-built apps for exact manifest required")
    for label in ("baseline", "candidate"):
        if getattr(a, f"{label}_app").resolve(strict=True) != (
            a.build_root / label / "ATC.app"
        ).resolve(strict=True):
            raise ValueError("external/unproven donor refused")
    if (
        hashlib.sha256(a.candidate_archive.read_bytes()).hexdigest()
        != receipt["candidate_archive_sha256"]
    ):
        raise ValueError("candidate archive identity mismatch")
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
    a.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    result: dict[str, Any] = {
        "complete": False,
        "root": str(root),
        "port": port,
        "baseline_version": baseline_version,
        "candidate_version": candidate_version,
        "build_source_head": receipt["source_head"],
        "build_source_archive_sha256": receipt["archive_sha256"],
        "build_result_sha256": hashlib.sha256(
            (a.build_root / "build-result.json").read_bytes()
        ).hexdigest(),
        "build_origin_artifacts": receipt["origin_artifacts"],
        "rollback_injection": "test-only installed image probe rejection" if a.rollback else None,
    }

    def save() -> None:
        (a.output / "result.json").write_text(json.dumps(result, indent=2))

    def observed_quit(pid: int) -> None:
        diagnostic: dict[str, Any] = {}
        result.setdefault("quit_attempts", []).append(diagnostic)
        try:
            quit_and_wait(pid, diagnostic, wait_seconds=a.ordinary_quit_wait_seconds)
        finally:
            save()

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
                terminal = wait_record(
                    root, lambda r: r["stage"] == "install_error" and r["pid"] == old.pid
                )
                diagnostic = wait_record(
                    root,
                    lambda r: r["stage"] == "install_error_status" and r["pid"] == old.pid,
                    start=records(root).index(terminal) + 1,
                )
                result["terminal"] = terminal
                result["rollback_status_receipt"] = diagnostic
                save()
                status = rollback_status(terminal, diagnostic, baseline)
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
            # Strict update-owned boundary: retained-work consent cannot hide
            # terminal resources left by maintenance/update/rollback.
            assert not tmux_servers(root), "update-owned terminal resource leak"
            observed_quit(current_pid)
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
            terminal_case: dict[str, Any] = {
                "case": "explicit_leave_work" if a.cold_quit_leave_work_running else "empty",
                "operator_cleanup": "separate; never acceptance",
            }
            result["cold_quit_terminal_inventory"] = terminal_case
            terminal_case["before"] = terminal_inventory(root)
            save()
            # The flag records the intended manual-consent scenario. It never
            # clicks a choice or substitutes for successful ordinary completion.
            classify_terminal_retention(
                terminal_case["before"], {}, explicit=a.cold_quit_leave_work_running
            )
            observed_quit(restart.pid)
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
            terminal_case["after"] = terminal_inventory(root, terminal_case["before"])
            save()
            terminal_case["intentionally_retained"] = classify_terminal_retention(
                terminal_case["before"],
                terminal_case["after"],
                explicit=a.cold_quit_leave_work_running,
            )
            assert sorted(result["tmux_servers_remaining"]) == sorted(
                key.removeprefix("socket:")
                for key in terminal_case["intentionally_retained"]
                if key.startswith("socket:")
            )
            result["unclassified_processes_remaining"] = unclassified_process_rows(
                result["owned_processes_remaining"], terminal_case["intentionally_retained"]
            )
            assert (
                not result["unclassified_processes_remaining"]
                and not result["listener_remaining"]
                and result["lease_released"]
            )
            for stage in (
                "production_candidate_rejected",
                "confirmation_rejected",
                "stale_rejected",
            ):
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
    b.add_argument(
        "--ordinary-apps",
        action="store_true",
        help="build normal main.rs apps for manual UI acceptance; run refuses these images",
    )
    b.add_argument("--build-python", default=sys.executable)
    b.add_argument("--signing-identity", help="explicit authorized post-review signing only")
    b.add_argument("--baseline-version", default="0.1.1")
    b.add_argument("--candidate-version", default="0.1.2")
    v = sub.add_parser("validate")
    v.add_argument("--build-root", type=Path, required=True)
    v.add_argument("--reviewed-head", required=True)
    r = sub.add_parser("run")
    for arg in (
        "baseline-app",
        "candidate-app",
        "baseline-provenance",
        "candidate-provenance",
        "candidate-archive",
    ):
        r.add_argument("--" + arg, type=Path, required=True)
    r.add_argument("--build-root", type=Path, required=True)
    r.add_argument("--platform", default="darwin-aarch64")
    r.add_argument("--rollback", action="store_true")
    r.add_argument(
        "--cold-quit-leave-work-running",
        action="store_true",
        help="explicit cold-Quit retained-work case; operator still handles consent manually; "
        "unknown/new terminal resources fail and cleanup remains separate",
    )
    r.add_argument(
        "--ordinary-quit-wait-seconds",
        type=int,
        choices=range(35, 301),
        default=35,
        metavar="35..300",
        help="time for parent to handle ordinary Quit consent manually; never auto-confirms",
    )
    r.add_argument("--consent-disposable-signed-update", action="store_true", required=True)
    for parser in (b, r):
        parser.add_argument("--reviewed-head", required=True)
        parser.add_argument("--manifest-url", type=https_url, required=True)
        parser.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    if a.action == "build":
        build(a)
    elif a.action == "validate":
        validate_build(a.build_root, a.reviewed_head)
        print("Retained source build validated; installed acceptance remains pending")
    else:
        run_fixture(a)


if __name__ == "__main__":
    main()
