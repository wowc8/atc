#!/usr/bin/env bash
# Full production build: PyInstaller → Vite → Tauri. Install deps separately.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
# Match the release workflow; do not silently build with a different bundler.
if [[ "$(cargo tauri --version)" != "tauri-cli 2.13.1" ]]; then
  echo "Install tauri-cli 2.13.1: cargo install tauri-cli --version 2.13.1 --locked" >&2
  exit 1
fi
echo "Building ATC production app..."
bash "$SCRIPT_DIR/build_sidecar.sh"
(cd "$ROOT_DIR/frontend" && npm run build)
(cd "$ROOT_DIR" && cargo tauri build "$@" -- --locked)
echo "Build complete."
