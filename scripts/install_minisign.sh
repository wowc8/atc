#!/usr/bin/env bash
# Ubuntu 22.04 has no minisign CLI package. Keep the release's Linux baseline
# and build the established upstream verifier, not a replacement implementation.
set -euo pipefail

if [[ "${RUNNER_OS:-}" == macOS ]]; then
  brew install minisign
else
  sudo apt-get update
  sudo apt-get install -y build-essential cmake pkg-config libsodium-dev curl ca-certificates
  build_dir=$(mktemp -d)
  trap 'rm -rf "$build_dir"' EXIT
  curl --fail --location --retry 3 \
    https://github.com/jedisct1/minisign/archive/refs/tags/0.11.tar.gz \
    --output "$build_dir/minisign.tar.gz"
  # Upstream 0.11 (tag feefda7af87f64342bd07bf446ceb0467cbd0fb4).
  echo "74c2c78a1cd51a43a6c98f46a4eabefbc8668074ca9aa14115544276b663fc55  $build_dir/minisign.tar.gz" | sha256sum --check --strict
  tar -xzf "$build_dir/minisign.tar.gz" -C "$build_dir"
  cmake -S "$build_dir/minisign-0.11" -B "$build_dir/build" -DCMAKE_BUILD_TYPE=Release
  cmake --build "$build_dir/build" --parallel 2
  sudo install -m 0755 "$build_dir/build/minisign" /usr/local/bin/minisign
fi
minisign -v
