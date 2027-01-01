"""Release-only trust gate; no Apple credentials or real signing commands used."""

import base64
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


def credentials(tmp_path: Path) -> dict[str, str]:
    return {
        **dict.fromkeys(release.REQUIRED, "fixture-not-a-secret"),
        "APPLE_API_KEY_BASE64": base64.b64encode(b"fixture-private-key").decode(),
        "RUNNER_TEMP": str(tmp_path),
    }


@pytest.mark.parametrize(
    "missing",
    [
        "APPLE_CERTIFICATE",
        "APPLE_CERTIFICATE_PASSWORD",
        "APPLE_API_ISSUER",
        "APPLE_API_KEY",
        "APPLE_API_KEY_BASE64",
    ],
)
def test_missing_credentials_fail_before_cargo(tmp_path: Path, missing: str) -> None:
    env = credentials(tmp_path)
    del env[missing]
    with pytest.raises(RuntimeError, match=missing), release.signing_environment(env):
        pytest.fail("must not build")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("fail", [False, True])
def test_key_absolute_private_and_cleaned(tmp_path: Path, fail: bool) -> None:
    env = credentials(tmp_path)
    env["APPLE_SIGNING_IDENTITY"] = "-"
    env["APPLE_API_KEY_BASE64"] = "\n" + env["APPLE_API_KEY_BASE64"] + "\n"
    env["APPLE_ID"] = "unwanted-auth-mode"
    key = None
    try:
        with release.signing_environment(env) as child:
            key = Path(child["APPLE_API_KEY_PATH"])
            assert key.is_absolute()
            assert key.read_bytes() == b"fixture-private-key"
            assert key.stat().st_mode & 0o777 == 0o600
            assert key.parent.stat().st_mode & 0o777 == 0o700
            assert child["APPLE_SIGNING_IDENTITY"] == release.IDENTITY
            assert "APPLE_API_KEY_BASE64" not in child
            assert "APPLE_ID" not in child
            if fail:
                raise RuntimeError("build failed")
    except RuntimeError:
        assert fail
    assert key is not None and not key.exists()
    assert env["APPLE_SIGNING_IDENTITY"] == "-"
    release.cleanup(env)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("interruption", [SystemExit, KeyboardInterrupt])
def test_key_cleanup_on_cancellation(
    tmp_path: Path,
    interruption: type[BaseException],
) -> None:
    key = None
    with pytest.raises(interruption), release.signing_environment(credentials(tmp_path)) as child:
        key = Path(child["APPLE_API_KEY_PATH"])
        assert key.exists()
        raise interruption()
    assert key is not None and not key.exists()


def test_invalid_base64_does_not_leak(tmp_path: Path) -> None:
    env = credentials(tmp_path)
    env["APPLE_API_KEY_BASE64"] = "sensitive invalid !"
    with (
        pytest.raises(RuntimeError, match="Invalid APPLE_API_KEY_BASE64") as error,
        release.signing_environment(env),
    ):
        pytest.fail("must not build")
    assert "sensitive" not in str(error.value)
    release.cleanup(env)
    assert not list(tmp_path.iterdir())


def test_linux_build_is_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    run = Mock()
    monkeypatch.setattr(release.sys, "platform", "linux")
    monkeypatch.setattr(release.subprocess, "run", run)
    release.main(["build", "--bundles", "deb,appimage", "--", "--locked"])
    assert run.call_args.args[0] == [
        "cargo",
        "tauri",
        "build",
        "--bundles",
        "deb,appimage",
        "--",
        "--locked",
    ]
    assert run.call_args.kwargs["check"] is True


@pytest.mark.parametrize("binary", ["atc", "atc-server"])
@pytest.mark.parametrize(
    "entitlement_body, error",
    [
        ("<true/>", None),
        (None, "Missing runtime entitlements"),
        ("", "Unexpected runtime entitlements"),
        ("<false/>", "Unexpected runtime entitlements"),
        (
            "<true/><key>com.apple.security.get-task-allow</key><true/>",
            "Unexpected runtime entitlements",
        ),
    ],
)
def test_signed_app_gate_checks_nested_binaries_and_ticket(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    binary: str,
    entitlement_body: str | None,
    error: str | None,
) -> None:
    app = tmp_path / "ATC.app"
    binaries = app / "Contents/MacOS"
    binaries.mkdir(parents=True)
    (app / "Contents/Info.plist").write_text(
        '<plist version="1.0"><dict><key>CFBundleExecutable</key>'
        "<string>atc</string></dict></plist>"
    )
    for name in ("atc", "atc-server"):
        (binaries / name).touch()
    calls: list[list[str]] = []

    def checked(args: list[str]) -> str:
        calls.append(args)
        if "--entitlements" in args:
            assert args == ["codesign", "--display", "--entitlements", "-", "--xml", args[-1]]
            if Path(args[-1]).name == binary:
                if entitlement_body is None:
                    return "Executable=fixture\n"
                if not entitlement_body:
                    return "<plist><dict/></plist>"
                body = entitlement_body
            else:
                body = "<true/>"
            return (
                '<plist version="1.0"><dict>'
                "<key>com.apple.security.cs.disable-library-validation</key>"
                f"{body}</dict></plist>"
            )
        return (
            f"Authority={release.IDENTITY}\nTeamIdentifier={release.TEAM}\nflags=0x10000(runtime)\n"
        )

    monkeypatch.setattr(release, "checked_output", checked)
    if error:
        with pytest.raises(RuntimeError, match=f"{error}: {binary}"):
            release.verify_app(app)
        assert not any(c[0] in ("xcrun", "spctl") for c in calls)
        return
    release.verify_app(app)
    assert sum("--verify" in c for c in calls) == 3
    assert ["xcrun", "stapler", "validate", str(app)] in calls
    assert ["spctl", "--assess", "--type", "execute", "--verbose=4", str(app)] in calls
    assert sum("--entitlements" in c for c in calls) == 2


@pytest.mark.parametrize(
    "signature",
    [
        "Signature=adhoc\n",
        "Authority=Developer ID Application: Other (OTHER)\n",
        f"Authority={release.IDENTITY}\nTeamIdentifier={release.TEAM}\n",
    ],
)
def test_invalid_identity_or_missing_hardened_runtime_rejected(
    signature: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(release, "checked_output", lambda _: signature)
    with pytest.raises(RuntimeError):
        release.verify_signature(tmp_path / "ATC", runtime=True)


def test_apple_tool_failure_is_redacted(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise subprocess.CalledProcessError(1, "tool", stderr="fixture-sensitive-output")

    monkeypatch.setattr(release.subprocess, "run", fail)
    with pytest.raises(RuntimeError, match="Trust verification failed") as error:
        release.checked_output(["codesign", "--verify", "ATC.app"])
    assert "fixture-sensitive-output" not in str(error.value)


@pytest.mark.parametrize("failure", [None, "build", "notarize", "verify"])
def test_macos_hook_order_and_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str | None,
) -> None:
    monkeypatch.setattr(release.sys, "platform", "darwin")
    monkeypatch.setattr(release.os, "environ", credentials(tmp_path))
    monkeypatch.setattr(release, "checked_output", lambda _: "tauri-cli 2.13.1")
    events: list[str] = []
    keys: list[Path] = []

    def build(args: list[str], **kwargs: object) -> None:
        events.append("build")
        env = kwargs["env"]
        assert isinstance(env, dict)
        key = Path(env["APPLE_API_KEY_PATH"])
        keys.append(key)
        assert key.exists()
        assert all("fixture" not in arg for arg in args)
        if failure == "build":
            raise subprocess.CalledProcessError(1, args)

    def verify(args: list[str], env: dict[str, str]) -> None:
        events.append("verify")
        assert Path(env["APPLE_API_KEY_PATH"]).exists()
        if failure == "verify":
            raise RuntimeError("rejected ticket")

    monkeypatch.setattr(release.subprocess, "run", build)
    monkeypatch.setattr(release, "release_dmg", lambda _: tmp_path / "ATC.dmg")

    def notarize(dmg: Path, env: dict[str, str]) -> None:
        events.append("notarize")
        assert Path(env["APPLE_API_KEY_PATH"]).exists()
        if failure == "notarize":
            raise RuntimeError("notarization rejected")

    monkeypatch.setattr(release, "notarize_dmg", notarize)
    monkeypatch.setattr(release, "verify_artifacts", verify)
    args = ["build", "--target", "aarch64-apple-darwin", "--bundles", "dmg", "--", "--locked"]
    if failure:
        with pytest.raises((RuntimeError, subprocess.CalledProcessError)):
            release.main(args)
    else:
        release.main(args)
    expected = ["build", "notarize", "verify"]
    if failure == "build":
        expected = ["build"]
    elif failure == "notarize":
        expected = ["build", "notarize"]
    assert events == expected
    assert keys and all(not key.exists() for key in keys)


@pytest.mark.parametrize("target", ["aarch64-apple-darwin", "x86_64-apple-darwin"])
@pytest.mark.parametrize("failure", [False, True])
def test_installer_checks_mounted_app_and_detaches_on_rejection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    target: str,
    failure: bool,
) -> None:
    monkeypatch.setattr(release, "ROOT", tmp_path)
    bundle = tmp_path / "src-tauri/target" / target / "release/bundle"
    dmg_dir = bundle / "dmg"
    dmg_dir.mkdir(parents=True)
    dmg = dmg_dir / "ATC.dmg"
    dmg.touch()
    commands: list[list[str]] = []
    apps: list[Path] = []

    def output(args: list[str]) -> str:
        commands.append(args)
        return ""

    def verify_app(app: Path) -> None:
        apps.append(app)
        assert app != bundle / "macos/ATC.app", "Tauri removes the intermediate app"
        if failure:
            raise RuntimeError("installer ticket rejected")

    monkeypatch.setattr(release, "checked_output", output)
    monkeypatch.setattr(release, "verify_signature", lambda _: None)
    monkeypatch.setattr(release, "verify_app", verify_app)
    args = ["build", "--target", target]
    if failure:
        with pytest.raises(RuntimeError, match="installer ticket rejected"):
            release.verify_artifacts(args, {"RUNNER_TEMP": str(tmp_path)})
    else:
        release.verify_artifacts(args, {"RUNNER_TEMP": str(tmp_path)})
    assert len(apps) == 1
    assert not (bundle / "macos/ATC.app").exists()
    validate, assess, attach, detach = commands
    assert validate == ["xcrun", "stapler", "validate", str(dmg)]
    assert assess[-1] == str(dmg) and "open" in assess
    assert attach[:4] == ["hdiutil", "attach", "-readonly", "-nobrowse"]
    assert detach == ["hdiutil", "detach", str(apps[0].parent)]
    assert not apps[0].parent.exists()
    assert not any("staple" in command for command in commands)  # verification is read-only


@pytest.mark.parametrize("flag", ["--no-sign", "--no-bundle"])
def test_release_rejects_unsigned_flags(monkeypatch: pytest.MonkeyPatch, flag: str) -> None:
    monkeypatch.setattr(release.sys, "platform", "darwin")
    run = Mock()
    monkeypatch.setattr(release.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="forbidden"):
        release.main(["build", flag])
    run.assert_not_called()


@pytest.mark.parametrize(
    "response",
    ["accepted", "invalid", "pending", "malformed", "array", "tool", "timeout", "staple"],
)
def test_final_dmg_notarization_is_fail_closed_and_redacted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, response: str
) -> None:
    env = credentials(tmp_path)
    env["APPLE_API_KEY_PATH"] = str(tmp_path / "AuthKey.p8")
    dmg = tmp_path / "ATC.dmg"
    events: list[str] = []
    monkeypatch.setattr(release, "verify_signature", lambda _: events.append("signature"))

    def submit(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        events.append("submit")
        assert args[:4] == ["xcrun", "notarytool", "submit", str(dmg)]
        assert args[args.index("--key") + 1] == env["APPLE_API_KEY_PATH"]
        assert args[args.index("--key-id") + 1] == env["APPLE_API_KEY"]
        assert args[args.index("--issuer") + 1] == env["APPLE_API_ISSUER"]
        assert "--wait" in args and "--timeout" in args and "json" in args
        assert kwargs == {"check": True, "capture_output": True, "text": True, "timeout": 1260}
        if response == "tool":
            raise subprocess.CalledProcessError(1, args, stderr="fixture-sensitive ::error::")
        if response == "timeout":
            raise subprocess.TimeoutExpired(args, 1260, stderr="fixture-sensitive")
        output = {
            "invalid": '{"status":"Invalid","message":"fixture-sensitive"}',
            "pending": '{"status":"In Progress"}',
            "malformed": "fixture-sensitive ::error::",
            "array": "[]",
        }.get(response, '{"status":"Accepted"}')
        return subprocess.CompletedProcess(args, 0, output, "")

    def staple(args: list[str]) -> str:
        assert args == ["xcrun", "stapler", "staple", str(dmg)]
        events.append("staple")
        if response == "staple":
            raise RuntimeError("stapling failed")
        return ""

    monkeypatch.setattr(release.subprocess, "run", submit)
    monkeypatch.setattr(release, "checked_output", staple)
    if response == "accepted":
        release.notarize_dmg(dmg, env)
        assert events == ["signature", "submit", "staple"]
    else:
        with pytest.raises(RuntimeError) as error:
            release.notarize_dmg(dmg, env)
        assert "fixture" not in str(error.value) and "::error::" not in str(error.value)
        assert events == (
            ["signature", "submit", "staple"] if response == "staple" else ["signature", "submit"]
        )


def test_workflow_gate_and_env_only_secret_transport() -> None:
    workflow = (ROOT / ".github/workflows/release.yml").read_text()
    assert "tauriScript: python3 scripts/release_build.py" in workflow
    assert "if: always() && runner.os == 'macOS'" in workflow
    assert "python3 scripts/release_build.py --cleanup" in workflow
    for name in release.REQUIRED:
        expression = "${{ runner.os == 'macOS' && secrets." + name + " || '' }}"
        assert f"{name}: {expression}" in workflow
    assert "tauri-apps/tauri-action@84b9d35b5fc46c1e45415bdb6144030364f7ebc5" in workflow
    # No interpolated secrets in executable shell bodies.
    import yaml

    config = yaml.safe_load(workflow)
    for step in config["jobs"]["build"]["steps"]:
        assert "secrets." not in step.get("run", "")
    # Only Intel Macs are excluded; Linux remains a shipped build.
    builds = config["jobs"]["build"]["strategy"]["matrix"]["include"]
    assert builds == [{
        "platform": "macos-15",
        "args": "--target aarch64-apple-darwin --bundles app,dmg",
        "rust_target": "aarch64-apple-darwin",
    }, {
        "platform": "ubuntu-22.04",
        "args": "--bundles deb,appimage",
        "rust_target": "x86_64-unknown-linux-gnu",
    }]
    assert "macos-15-intel" not in workflow
    assert "Install Linux system deps" in workflow
    assert "--pattern '*.AppImage*'" in workflow
