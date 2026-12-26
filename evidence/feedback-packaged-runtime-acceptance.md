# Packaged runtime acceptance — Sol

Base: `fdc3c895e29974e635e71e6ce95cd368844af0a5` (the supplied `385fdc...` was an invalid concatenated reference; PR385's actual checkout HEAD was verified). Reviewer checkout untouched.
Worktree: `/Users/mcole_studio/AI_Stack/agents/stack_overflow/atc-packaged-runtime-sol`.

## Changes
- Frozen entry dispatch now consumes `--maintenance-review-worker` before importing normal app/factory/settings; normal mode uses the established app main and configured owned shutdown runner.
- Shared release build recipe uses one explicitly selectable interpreter (`ATC_BUILD_PYTHON`, default python3) for preflight and `-m PyInstaller`. New preflight validates every declared runtime distribution/version and critical dynamic Uvicorn imports. Incomplete environments now fail before producing misleading artifacts.
- Regression tests cover missing uvicorn, early dispatch, and actual executable normal/worker startup. Child executable receives no PYTHONPATH, no source interpreter, cwd `/`, disposable HOME/ATC_HOME and isolated tmux socket root.

## Exact successful commands
```sh
/Users/mcole_studio/AI_Stack/agents/skunkworks/workspace/atc/.venv/bin/python -m venv --system-site-packages /tmp/atc-sol-package-venv
/tmp/atc-sol-package-venv/bin/python -m pip install pyinstaller==6.22.3
/tmp/atc-sol-package-venv/bin/python -m pip install '.[dev]'
ATC_BUILD_PYTHON=/tmp/atc-sol-package-venv/bin/python bash scripts/build_sidecar.sh
mkdir -p /tmp/atc-sol-runtime-tmux
PYTHONPATH="$PWD/src" ATC_TEST_TMUX_TMPDIR=/tmp/atc-sol-runtime-tmux ATC_TEST_SIDECAR="$PWD/src-tauri/binaries/atc-server-aarch64-apple-darwin" /tmp/atc-sol-package-venv/bin/python -m pytest -q tests/unit/test_packaged_runtime.py tests/unit/test_sidecar_build_contract.py
npm ci --prefix frontend
npm run build --prefix frontend
cargo build --manifest-path src-tauri/Cargo.toml --locked
mkdir -p /tmp/atc-sol-native-home /tmp/atc-sol-native-tmux
HOME=/tmp/atc-sol-native-home ATC_HOME=/tmp/atc-sol-native-home TMUX_TMPDIR=/tmp/atc-sol-native-tmux src-tauri/target/debug/atc
```

## Results
- Real PyInstaller arm64 binary built successfully using supported installed Python 3.14.4, pinned release PyInstaller 6.22.3. CI uses Python3.12; that matrix was not executed. Dependency snapshot: `build-environment.txt`.
- Sidecar SHA256: `a5c7a26f89a4c777c56ca400f7edd6c1a37c07d4f6812189c28685d338173663` at `src-tauri/binaries/atc-server-aarch64-apple-darwin` (retained, ignored build output).
- 4 tests passed in 12.43s (`packaged-runtime-tests.log`). Real worker inherits canonical home lease FD, socketpair FD AND native-bound listener FD; unauthenticated HTTP401, authenticated review200, health runtime_enabled=false, mutation403; stop/stopped handshake, exit0, listener closed.
- Normal binary reaches health200, completes awaited lifespan cleanup, listener closes. Uvicorn deliberately re-raises SIGTERM after shutdown, propagated by PyInstaller as -15, not exit0. Initial assertion expected0 and failed; test now requires shutdown-complete log AND closed listener and documented signal status.
- Real Tauri dev executable compiled, automatically spawned this frozen sidecar, rendered Dashboard/Tower idle with zero projects in native webview. `tauri-native-screen.png` visually inspected: meaningful rendered Dashboard, no startup gate/error. Native HTTP and websocket requests visible in `tauri-native-backend.log`. `native-sha256.txt` pins native executable and copied sidecar.
- Actual native PID58672 quit using targeted foreground activation and Cmd-Q. Native shell and both sidecar PIDs58676/58678 gone; port8420 connection refused afterward.
- Isolated tmux servers survive normal backend shutdown/Quit (existing out-of-scope lifecycle defect): manually stopped ONLY owned socket roots `/tmp/atc-sol-runtime-tmux` (server58454/shell58455) and `/tmp/atc-sol-native-tmux` (server58722/shell58723). This is not a fully automatic tmux teardown pass. Other preexisting servers left untouched.

## Errors/caveats
- First isolated venv did not inherit packages from its creating venv; preflight correctly reported missing fastapi. Installed full declared project dependencies into owned venv, not the supported shared venv. Initial sitecustomize warning mentioned missing hermes_constants; successful build log retained separately.
- Initial Cargo build rejected absent frontend/dist; built exact owned frontend and reran unchanged Cargo command successfully. No signing/key changes.
- First native health request raced startup; retry reached200. First AppleScript targeted tracked shell PID58668, not real app58672; corrected using live process discovery.
- npm reports 27 dependency vulnerabilities; frontend bundle/chunk and Cargo dead-code warnings retained. No unrelated dependency upgrades attempted.
- Console session lock flag absent. Used existing macOS graphical display; did not provision/reconfigure a virtual display. Screenshot proves actual native rendering, not distribution trust.
- No external distribution, notarization, private keys, updater installation, review_sessions changes, or provider launches. Native full maintenance UI transaction and signed installer acceptance remain separate gates.
