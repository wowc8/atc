"""Distribution artifact trust contracts; no real Apple credentials or signing."""

import importlib.util
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_build", ROOT / "scripts/release_build.py")
assert SPEC and SPEC.loader
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


@pytest.mark.parametrize("target", ["aarch64-apple-darwin", "x86_64-apple-darwin"])
@pytest.mark.parametrize(
    "failure",
    [
        None,
        "dmg",
        "dmg-ticket",
        "dmg-gatekeeper",
        "app",
        "shell",
        "sidecar",
        "identity",
        "team",
        "runtime",
        "entitlements",
        "missing-entitlements",
        "extra-entitlements",
        "ticket",
        "gatekeeper",
        "missing-app",
    ],
)
def test_dmg_only_full_trust_chain(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    target: str,
    failure: str | None,
) -> None:
    """Real verifier composition, with only OS subprocesses simulated."""
    import shutil

    monkeypatch.setattr(release, "ROOT", tmp_path)
    bundle = tmp_path / "src-tauri/target" / target / "release/bundle"
    dmg_dir = bundle / "dmg"
    dmg_dir.mkdir(parents=True)
    dmg = dmg_dir / "ATC.dmg"
    dmg.touch()
    calls: list[list[str]] = []
    mount: Path | None = None

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        nonlocal mount
        calls.append(args)
        assert kwargs == {"check": True, "capture_output": True, "text": True}
        output = ""
        reject = False
        if args[:2] == ["hdiutil", "attach"]:
            mount = Path(args[args.index("-mountpoint") + 1])
            if failure != "missing-app":
                app = mount / "ATC.app"
                binaries = app / "Contents/MacOS"
                binaries.mkdir(parents=True)
                (app / "Contents/Info.plist").write_text(
                    "<plist><dict><key>CFBundleExecutable</key><string>atc</string></dict></plist>"
                )
                for name in ("atc", "atc-server"):
                    (binaries / name).touch()
        elif args[:2] == ["hdiutil", "detach"]:
            assert mount is not None
            if (mount / "ATC.app").exists():
                shutil.rmtree(mount / "ATC.app")
        elif args[0] == "codesign":
            path = Path(args[-1])
            assert path.exists() or failure == "missing-app"
            if "--verify" in args:
                assert "--deep" in args and "--strict" in args
                rejected_name = {
                    "dmg": "ATC.dmg",
                    "app": "ATC.app",
                    "shell": "atc",
                    "sidecar": "atc-server",
                }.get(failure or "")
                reject = path.name == rejected_name or not path.exists()
            elif "--entitlements" in args:
                assert args == ["codesign", "--display", "--entitlements", "-", "--xml", str(path)]
                output = (
                    "<plist><dict><key>com.apple.security.cs.disable-library-validation</key>"
                    "<true/></dict></plist>"
                    if failure != "entitlements"
                    else "<plist><dict/></plist>"
                )
                if failure == "missing-entitlements":
                    output = "Executable=fixture\n"
                if failure == "extra-entitlements":
                    output = output.replace(
                        "</dict>", "<key>com.apple.security.get-task-allow</key><true/></dict>"
                    )
            else:
                output = (
                    f"Authority={release.IDENTITY}\nTeamIdentifier={release.TEAM}\n"
                    "flags=0x10000(runtime)\n"
                )
                if path.name == "atc-server":
                    if failure == "identity":
                        output = output.replace(release.IDENTITY, "Other")
                    if failure == "team":
                        output = output.replace(release.TEAM, "OTHER")
                    if failure == "runtime":
                        output = output.replace("(runtime)", "")
        elif args[:3] == ["xcrun", "stapler", "validate"]:
            reject = failure == ("dmg-ticket" if args[-1] == str(dmg) else "ticket")
        elif args[0] == "spctl":
            if args[-1] == str(dmg):
                assert args == [
                    "spctl",
                    "--assess",
                    "--type",
                    "open",
                    "--context",
                    "context:primary-signature",
                    "--verbose=4",
                    str(dmg),
                ]
                reject = failure == "dmg-gatekeeper"
            else:
                reject = failure == "gatekeeper"
        else:
            pytest.fail(f"Unexpected tool: {args}")
        if reject:
            raise subprocess.CalledProcessError(
                1, args, stderr="rejected fixture-secret\n::error::x"
            )
        return subprocess.CompletedProcess(args, 0, output, "")

    monkeypatch.setattr(release.subprocess, "run", run)
    args = ["build", "--target", target, "--bundles", "dmg"]
    if failure:
        with pytest.raises(RuntimeError) as error:
            release.verify_artifacts(args, {"RUNNER_TEMP": str(tmp_path)})
        assert "fixture-secret" not in str(error.value)
    else:
        release.verify_artifacts(args, {"RUNNER_TEMP": str(tmp_path)})
        assert sum("--verify" in call for call in calls) == 4
        assert sum("--entitlements" in call for call in calls) == 2
        assert any(call[:3] == ["xcrun", "stapler", "validate"] for call in calls)
        assert any(call[0] == "spctl" for call in calls)
    assert not (bundle / "macos/ATC.app").exists()
    if failure in ("dmg", "dmg-ticket", "dmg-gatekeeper"):
        assert mount is None  # invalid installer rejected before mounting
    else:
        assert mount is not None
        assert calls[-1] == ["hdiutil", "detach", str(mount)]
        assert not mount.exists()


@pytest.mark.parametrize("count", [0, 2])
def test_ambiguous_or_missing_dmg_fails_before_tools(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    count: int,
) -> None:
    monkeypatch.setattr(release, "ROOT", tmp_path)
    dmg_dir = tmp_path / "src-tauri/target/aarch64-apple-darwin/release/bundle/dmg"
    dmg_dir.mkdir(parents=True)
    for index in range(count):
        (dmg_dir / f"ATC-{index}.dmg").touch()
    run = Mock()
    monkeypatch.setattr(release.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="exactly one release DMG"):
        release.verify_artifacts(["build", "--target", "aarch64-apple-darwin"], {})
    run.assert_not_called()


@pytest.mark.parametrize(
    "failure", ["cancel", "busy", "both", "partial-attach", "attach", "cleanup-only"]
)
def test_mount_cleanup_failure_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    monkeypatch.setattr(release, "ROOT", tmp_path)
    dmg_dir = tmp_path / "src-tauri/target/aarch64-apple-darwin/release/bundle/dmg"
    dmg_dir.mkdir(parents=True)
    (dmg_dir / "ATC.dmg").touch()
    calls: list[list[str]] = []
    mounted = False

    def output(args: list[str]) -> str:
        nonlocal mounted
        calls.append(args)
        if args[:2] == ["hdiutil", "attach"]:
            mounted = failure != "attach"
            if failure in ("partial-attach", "attach"):
                raise RuntimeError("attach failed")
        if args[:2] == ["hdiutil", "detach"]:
            if failure in ("both", "cleanup-only") or (failure == "busy" and "-force" not in args):
                raise RuntimeError("resource busy")
            mounted = False
        return ""

    def app(_: Path) -> None:
        if failure == "cancel":
            raise SystemExit(143)
        if failure != "cleanup-only":
            raise RuntimeError("invalid sidecar signature")

    monkeypatch.setattr(release, "checked_output", output)
    monkeypatch.setattr(release, "verify_signature", lambda _: None)
    monkeypatch.setattr(release, "verify_app", app)
    monkeypatch.setattr(release.os.path, "ismount", lambda _: mounted)
    expected = SystemExit if failure == "cancel" else RuntimeError
    with pytest.raises(expected) as error:
        release.verify_artifacts(
            ["build", "--target", "aarch64-apple-darwin"], {"RUNNER_TEMP": str(tmp_path)}
        )
    attach = next(call for call in calls if call[:2] == ["hdiutil", "attach"])
    mount = Path(attach[attach.index("-mountpoint") + 1])
    if failure == "attach":
        assert len(calls) == 3
        assert not mount.exists()
        return
    assert calls[-1][:2] == ["hdiutil", "detach"]
    if failure in ("busy", "both", "cleanup-only"):
        assert calls[-1][2] == "-force"
        assert sum(call[:2] == ["hdiutil", "detach"] for call in calls) == 2
    assert mount.exists() == (failure in ("both", "cleanup-only"))
    if failure == "both":
        assert "invalid sidecar signature" in str(error.value)
        assert "cleanup failed" in str(error.value)


@pytest.mark.parametrize("reject", [False, True])
def test_retained_standalone_app_is_also_required(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reject: bool
) -> None:
    monkeypatch.setattr(release, "ROOT", tmp_path)
    bundle = tmp_path / "src-tauri/target/aarch64-apple-darwin/release/bundle"
    standalone = bundle / "macos/ATC.app"
    standalone.mkdir(parents=True)
    (bundle / "dmg").mkdir()
    (bundle / "dmg/ATC.dmg").touch()
    apps: list[Path] = []
    commands: list[list[str]] = []

    def app(path: Path) -> None:
        apps.append(path)
        if reject:
            raise RuntimeError("retained app rejected")

    def output(args: list[str]) -> str:
        commands.append(args)
        return ""

    monkeypatch.setattr(release, "verify_signature", lambda _: None)
    monkeypatch.setattr(release, "verify_app", app)
    monkeypatch.setattr(release, "checked_output", output)
    args = ["build", "--target", "aarch64-apple-darwin", "--bundles", "app,dmg"]
    if reject:
        with pytest.raises(RuntimeError, match="retained app rejected"):
            release.verify_artifacts(args, {"RUNNER_TEMP": str(tmp_path)})
        assert apps == [standalone]
        assert len(commands) == 2  # container gates precede the standalone app
    else:
        release.verify_artifacts(args, {"RUNNER_TEMP": str(tmp_path)})
        assert len(apps) == 2 and apps[0] == standalone
        assert apps[1].name == "ATC.app" and apps[1] != standalone
        assert commands[-1] == ["hdiutil", "detach", str(apps[1].parent)]
        assert not apps[1].parent.exists()


@pytest.mark.parametrize(
    "diagnostic, reason",
    [
        ("No such file or directory", "artifact missing"),
        ("code object is not signed at all", "unsigned code object"),
        ("a sealed resource is missing or invalid", "invalid sealed resource"),
        ("rejected", "assessment rejected"),
    ],
)
def test_failure_context_is_useful_without_raw_output(
    monkeypatch: pytest.MonkeyPatch,
    diagnostic: str,
    reason: str,
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise subprocess.CalledProcessError(
            42,
            "tool",
            output="fixture-stdout-secret",
            stderr=f"{diagnostic}\nfixture-secret\n::error::injected\x1b[31m",
        )

    monkeypatch.setattr(release.subprocess, "run", fail)
    with pytest.raises(RuntimeError) as error:
        release.checked_output(["codesign", "--verify", "/tmp/ATC.app"])
    message = str(error.value)
    assert "codesign --verify /tmp/ATC.app" in message
    assert "exit=42" in message and reason in message
    assert "fixture" not in message and "::error::" not in message and "\x1b" not in message
