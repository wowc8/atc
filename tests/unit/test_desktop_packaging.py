"""Packaging contract: exercise scripts with fake tools, never launch ATC."""

import json
import os
import plistlib
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_tauri_graph_and_bundle_configuration() -> None:
    cargo = tomllib.loads((ROOT / "src-tauri/Cargo.toml").read_text())
    lock = tomllib.loads((ROOT / "src-tauri/Cargo.lock").read_text())
    versions = {p["name"]: p["version"] for p in lock["package"]}
    assert cargo["dependencies"]["tauri"]["version"] == "=2.13.1"
    assert versions["tauri"] == "2.13.1"
    assert versions["tauri-plugin-shell"] == "2.6.0"
    target = cargo["target"]['cfg(any(target_os = "macos", windows, target_os = "linux"))']
    assert target["dependencies"]["tauri-plugin-shell"] == "=2.6.0"
    package = json.loads((ROOT / "frontend/package.json").read_text())
    npm_lock = json.loads((ROOT / "frontend/package-lock.json").read_text())
    assert package["dependencies"]["@tauri-apps/api"] == "2.13.0"
    assert npm_lock["packages"]["node_modules/@tauri-apps/api"]["version"] == "2.13.0"
    config = json.loads((ROOT / "src-tauri/tauri.conf.json").read_text())
    assert config["bundle"]["active"] is True
    assert config["bundle"]["macOS"]["signingIdentity"] == (
        "Developer ID Application: MATTHEW MADISON COLE (EU5WH62X97)"
    )
    assert all(icon.endswith(".png") for icon in config["bundle"]["icon"])


def test_macos_python_loader_entitlement_is_bundle_scoped() -> None:
    config = json.loads((ROOT / "src-tauri/tauri.conf.json").read_text())
    macos = config["bundle"]["macOS"]
    assert macos["hardenedRuntime"] is True
    assert macos["entitlements"] == "entitlements.plist"
    entitlements = plistlib.loads((ROOT / "src-tauri" / macos["entitlements"]).read_bytes())
    # No JIT, unsigned-executable-memory, DYLD environment, or debugger exceptions.
    assert entitlements == {"com.apple.security.cs.disable-library-validation": True}


@pytest.mark.parametrize(
    ("target", "arch"),
    [
        ("aarch64-apple-darwin", "arm64"),
        ("x86_64-apple-darwin", "x86_64"),
        ("x86_64-unknown-linux-gnu", None),
    ],
)
def test_native_sidecar_output_and_cross_build_rejection(
    tmp_path: Path, target: str, arch: str | None
) -> None:
    root = tmp_path / "repo with spaces"
    (root / "scripts").mkdir(parents=True)
    (root / "src-tauri").mkdir()
    script = root / "scripts/build_sidecar.sh"
    shutil.copyfile(ROOT / "scripts/build_sidecar.sh", script)
    tools = tmp_path / "tools"
    tools.mkdir()
    log = tmp_path / "calls"
    stubs = {
        "rustc": f'#!/bin/bash\nprintf "host: {target}\\n"\n',
        "selected python": (
            '#!/bin/bash\n'
            'if [[ "$1" == */check_sidecar_dependencies.py ]]; then\n'
            '  printf "%s\\n" "$1" > "$CALLS.preflight"\n'
            '  exit 0\n'
            'fi\n'
            '[[ "$1" == "-m" && "$2" == "PyInstaller" ]] || exit 91\n'
            '[[ -f "$CALLS.preflight" ]] || exit 92\n'
            'shift 2\nprintf "%s\\n" "$@" > "$CALLS"\n'
            'printf "%s" "$PYTHONPATH" > "$CALLS.pythonpath"\n'
            'mkdir -p "$2"\nprintf sidecar > "$2/atc-server"\n'
        ),
        "lipo": '#!/bin/bash\nprintf "%s\\n" "$@" >> "$CALLS"\n',
    }
    for name, content in stubs.items():
        tool = tools / name
        tool.write_text(content)
        tool.chmod(0o755)
    env = {
        **os.environ, "PATH": f"{tools}:/usr/bin:/bin", "CALLS": str(log),
        "ATC_BUILD_PYTHON": str(tools / "selected python"),
    }
    result = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert Path(f"{log}.pythonpath").read_text().split(":")[0] == str(root / "src")
    assert (root / f"src-tauri/binaries/atc-server-{target}").is_file()
    calls = log.read_text().splitlines()
    assert calls[:2] == ["--distpath", str(root / "src-tauri/binaries")]
    assert "--verify_arch" not in calls  # lipo uses single-dash -verify_arch
    if arch:
        assert calls[-2:] == ["-verify_arch", arch]
    else:
        assert "-verify_arch" not in calls
    log.unlink()
    Path(f"{log}.preflight").unlink()
    result = subprocess.run(
        ["bash", str(script), "not-the-native-target"], env=env, capture_output=True, text=True
    )
    assert result.returncode != 0
    assert "native" in result.stderr.lower()
    assert not log.exists(), "cross-build rejection must happen before PyInstaller"
    assert not Path(f"{log}.preflight").exists()


def test_local_and_release_builds_share_locked_packaging() -> None:
    local = (ROOT / "scripts/build_app.sh").read_text()
    workflow = (ROOT / ".github/workflows/release.yml").read_text()
    for content in (local, workflow):
        assert "build_sidecar.sh" in content
        assert "--locked" in content
        assert "2.13.1" in content
    assert "--distpath dist" not in workflow
    assert "Generate macOS .icns" not in workflow
    spec = (ROOT / "src-tauri/atc-server.spec").read_text()
    assert "collect_all('atc')" in spec
    assert "distpath=" not in spec


def test_local_build_forwards_locked_to_cargo_not_tauri(tmp_path: Path) -> None:
    (tmp_path / "scripts").mkdir()
    (tmp_path / "frontend").mkdir()
    shutil.copyfile(ROOT / "scripts/build_app.sh", tmp_path / "scripts/build_app.sh")
    (tmp_path / "scripts/build_sidecar.sh").write_text("exit 0\n")
    tools = tmp_path / "tools"
    tools.mkdir()
    cargo = tools / "cargo"
    cargo.write_text(
        '#!/bin/bash\nif [[ "$2" == "--version" ]]; then\n'
        '  printf "tauri-cli 2.13.1\\n"\nelse\n'
        '  printf "%s\\n" "$@" > "$CALLS"\nfi\n'
    )
    cargo.chmod(0o755)
    npm = tools / "npm"
    npm.write_text("#!/bin/bash\nexit 0\n")
    npm.chmod(0o755)
    log = tmp_path / "calls"
    result = subprocess.run(
        ["bash", str(tmp_path / "scripts/build_app.sh"), "--bundles", "app,dmg", "--ci"],
        env={**os.environ, "PATH": f"{tools}:/usr/bin:/bin", "CALLS": str(log)},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert log.read_text().splitlines() == [
        "tauri",
        "build",
        "--bundles",
        "app,dmg",
        "--ci",
        "--",
        "--locked",
    ]
    workflow = (ROOT / ".github/workflows/release.yml").read_text()
    # Release builds also bind the native version to the validated release tag.
    # Keep the config override on Tauri's side of the Cargo argument separator.
    assert (
        "args: ${{ matrix.args }} --config "
        "${{ github.workspace }}/.generated-release-config.json -- --locked"
    ) in workflow
