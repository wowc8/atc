#!/usr/bin/env bash
# Shared native-only PyInstaller recipe for local builds and the release matrix.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
HOST_TARGET="$(rustc -vV | sed -n 's/^host: //p')"
RUST_TARGET="${1:-$HOST_TARGET}"
if [[ "$RUST_TARGET" != "$HOST_TARGET" ]]; then
  echo "PyInstaller requires a native runner: host=$HOST_TARGET target=$RUST_TARGET" >&2
  exit 1
fi
PYTHON="${ATC_BUILD_PYTHON:-python3}"
# Fail before freezing if the selected build interpreter lacks runtime dependencies.
# A successful PyInstaller analysis alone does not reject missing imports.
"$PYTHON" "$SCRIPT_DIR/check_sidecar_dependencies.py"
mkdir -p "$ROOT_DIR/src-tauri/binaries"
# collect_all must inspect this checkout, not a stale installed ATC package.
(cd "$ROOT_DIR" && PYTHONPATH="$ROOT_DIR/src${PYTHONPATH:+:$PYTHONPATH}" \
  "$PYTHON" -m PyInstaller --distpath "$ROOT_DIR/src-tauri/binaries" --noconfirm src-tauri/atc-server.spec)
SIDECAR="$ROOT_DIR/src-tauri/binaries/atc-server"
case "$RUST_TARGET" in
  aarch64-apple-darwin) lipo "$SIDECAR" -verify_arch arm64 ;;
  x86_64-apple-darwin) lipo "$SIDECAR" -verify_arch x86_64 ;;
esac
mv "$SIDECAR" "${SIDECAR}-${RUST_TARGET}"
chmod +x "${SIDECAR}-${RUST_TARGET}"
