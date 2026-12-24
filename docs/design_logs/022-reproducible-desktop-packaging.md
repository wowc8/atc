# 022 — Reproducible desktop packaging inputs

## Decision

Preserve the expanded terminal runtime and process-group cleanup unchanged.
Use the proven Rust graph (Tauri 2.13.1, shell 2.6.0, process 2.3.1,
build 2.8.1), exact direct constraints and committed `src-tauri/Cargo.lock`.
Frontend API 2.13.0 matches the Rust core minor version. Both local packaging
and release CI use Tauri CLI 2.13.1 and `--locked`; CI pins Rust 1.95.0 and
PyInstaller 6.22.3. These pins freeze the Tauri graph, not all Python transitive
dependencies or the entire runner image, and do not promise bit-identical output.

`build_sidecar.sh` is the shared native-only recipe. It sets PyInstaller's global
`--distpath` explicitly (the EXE spec keyword did not do so), then checks macOS
architecture before installing the target-suffixed sidecar. The spec includes
ATC data/dynamic imports, as the previous CI `--collect-all atc` recipe did.
Intel macOS and Linux retain native runners; a cross-target request fails before
PyInstaller, rather than mislabelling a native sidecar. The script prepends this
checkout's `src` to PyInstaller's PYTHONPATH so data/dynamic-import collection cannot
silently read a stale installed ATC package. Cargo's `--locked` is forwarded after
Tauri's `--` separator, not passed as an unsupported Tauri CLI option.

The tracked bundle configuration enables packaging and uses the existing PNG
icons. Tauri generates platform icons from these; the malformed legacy ICO and
CI-only icon injection are no longer inputs. macOS `signingIdentity: "-"` makes
the bundler ad-hoc sign the complete app **before** creating the DMG. This is
not Developer ID signing or notarization and does not establish Gatekeeper trust.
A future signed distribution may override this setting with its authorized
Developer ID identity and credentials.

## Repeatable local command

Install application/PyInstaller dependencies into an isolated virtualenv and
install `cargo install tauri-cli --version 2.13.1 --locked --root <tool-prefix>`
separately. Put that virtualenv and tool prefix first on PATH, then:

```sh
npm ci --prefix frontend
bash scripts/build_app.sh --bundles app,dmg --ci
```

No PATH shim, JSON config override, follow-up bundle command or manual re-sign is
required. Do not launch while another worker owns native validation. Artifact
integrity, native runtime acceptance and CI/downloaded-installer validation are
separate gates; building does not authorize merge or release.

## Regression coverage

`tests/unit/test_desktop_packaging.py` checks the committed dependency/config
contract and executes the shared sidecar script with stubbed tools, including
paths with spaces, ARM/Intel macOS architecture checks, Linux output, and rejection
of cross-target packaging. Real local ARM app/DMG construction and deep strict
signature verification are additional integration checks, not mocked acceptance.
