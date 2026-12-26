# 024 — Developer ID release signing and notarization

## Decision and scope

Replace the explicit ad-hoc macOS bundle identity with
`Developer ID Application: MATTHEW MADISON COLE (EU5WH62X97)`. Keep hardened runtime
and the existing `entitlements.plist` unchanged. The library-validation exception
still applies to both the shell and PyInstaller sidecar; switching the outer
signature does not re-sign Python's extracted onefile contents. Removing that
exception requires a separately validated packaging change.

Tag-triggered release CI retains native Apple Silicon, native Intel and Linux
runners, Tauri CLI **2.13.1 --locked**, Cargo's existing `-- --locked` forwarding,
and the shared native sidecar recipe. Linux still runs the same Cargo Tauri build
without requiring Apple credentials. This decision supersedes the ad-hoc
**distribution policy** in decision 022, not its dependency/runtime decisions.

## Fail-closed build/upload boundary

The existing Tauri action now invokes `python3 scripts/release_build.py build ...`
instead of invoking Cargo directly. On macOS the hook:

1. Requires every credential listed below; missing/blank values fail the build.
2. Enforces CLI 2.13.1 and the exact Developer ID identity, even if an inherited
   `APPLE_SIGNING_IDENTITY` asks for ad-hoc signing. Explicit unsigned/unbundled
   build flags are rejected. No release fallback signs ad-hoc.
3. Decodes the API private key into a unique **absolute** path below
   `$RUNNER_TEMP/atc-notarization`, with 0700 directories and a 0600 key file.
   Wrapped base64 is accepted; malformed/empty base64 fails without value logging.
   Secrets enter through the action's `env`, never shell interpolation. The child
   receives `APPLE_API_KEY_PATH`; the encoded key and alternate Apple-ID auth
   variables are removed from its environment. No key is written in the checkout.
4. Lets Tauri import the P12 certificate, sign nested binaries/app, submit/wait for
   notarization, staple the app, then create/sign the DMG. No manual re-signing or
   provider/tool substitution is introduced.
5. Requires deep/strict signature validity, the exact Developer ID authority and
   Team ID on the app, shell and sidecar, plus hardened runtime and the existing
   exact entitlements on both executables. The shell filename is read from
   `CFBundleExecutable`, not guessed from the product name.
6. Requires `xcrun stapler validate` and Gatekeeper execution assessment on the app.
   Verifies the DMG signature, mounts it read-only, and repeats the app/executable,
   ticket and Gatekeeper checks on **the app inside the actual installer**. The
   mount is detached in `finally`, including validation failure.
7. Returns success to tauri-action only after those gates pass. The action only
   discovers/uploads the artifacts after the hook returns. Failure prevents this
   matrix job's uploads (it does not retract successful assets from another job).

The private-key context removes the key on success, exceptions, and ordinary
SIGTERM/interrupt unwinding. An `always()` macOS workflow cleanup also removes the
job-owned temporary key directory. An abrupt host loss/SIGKILL cannot promise
in-process cleanup; these jobs use disposable hosted runners, not persistent
self-hosted key storage. Tauri owns its temporary certificate/keychain lifecycle.
Do not enable shell tracing or print environments/decoded files for diagnosis.

| GitHub secret | Meaning / Tauri transport |
|---|---|
| `APPLE_CERTIFICATE` | Base64 Developer ID Application P12; imported by Tauri |
| `APPLE_CERTIFICATE_PASSWORD` | P12 export password; consumed by Tauri |
| `APPLE_API_ISSUER` | App Store Connect API issuer ID |
| `APPLE_API_KEY` | API **key ID**, not private-key contents |
| `APPLE_API_KEY_BASE64` | Base64 P8; decoded to `APPLE_API_KEY_PATH` by hook |

## Pinned-tool behavior checked from source

Do not copy older examples that pass the private key itself in `APPLE_API_KEY`,
use a relative API-key path, or assume credential provisioning changes an explicit
ad-hoc identity. Source inspected for this implementation:

- [CLI 2.13.1 `src/interface/rust.rs`](https://docs.rs/crate/tauri-cli/2.13.1/source/src/interface/rust.rs):
  `APPLE_SIGNING_IDENTITY` overrides config. Its packaged Cargo.lock selects
  **tauri-bundler 2.11.1** and **tauri-macos-sign 2.5.0** under `cargo install --locked`.
- [Bundler 2.11.1 `macos/sign.rs`](https://docs.rs/crate/tauri-bundler/2.11.1/source/src/bundle/macos/sign.rs):
  certificate/password trigger certificate import; identity mismatch errors;
  notarization API mode consumes key ID, issuer and **path**.
- [Bundler `macos/app.rs`](https://docs.rs/crate/tauri-bundler/2.11.1/source/src/bundle/macos/app.rs):
  missing notarization auth can merely **warn and skip**, hence our mandatory
  credential preflight and independent ticket validation.
- [macOS signer 2.5.0 `lib.rs`](https://docs.rs/crate/tauri-macos-sign/2.5.0/source/src/lib.rs):
  submits a zipped app using `notarytool --wait`, requires Accepted and staples
  the app. Its `keychain.rs` owns certificate import and keychain Drop cleanup.
- [Bundler `macos/dmg/mod.rs`](https://docs.rs/crate/tauri-bundler/2.11.1/source/src/bundle/macos/dmg/mod.rs):
  creates the DMG after app bundling and signs it for a non-ad-hoc identity;
  **does not separately notarize/staple the DMG**. Thus we validate the stapled
  app inside the DMG, not `stapler validate installer.dmg`. A signed DMG alone
  is not proof its contained app is notarized.
- Tauri action `v0` resolved to
  [`84b9d35b5fc46c1e45415bdb6144030364f7ebc5`](https://github.com/tauri-apps/tauri-action/tree/84b9d35b5fc46c1e45415bdb6144030364f7ebc5/src):
  `runner.ts` appends `build` and args to the custom script; `build.ts` awaits
  it before artifact discovery; `index.ts` awaits builds before release upload.
  The action is now pinned to that inspected commit so the upload-boundary
  contract cannot silently drift with the moving `@v0` reference.

## Validation and shipping handoff

`tests/unit/test_release_signing.py` uses synthetic credentials/mocked Apple tools
and checks missing credentials, private absolute key paths/permissions, exception
cleanup, identity/runtime rejection, app/sidecar entitlements, ticket/Gatekeeper
commands, mounted-installer verification/detachment, macOS build-before-verify
ordering, unsigned-flag rejection, env-only transport and Linux passthrough.
`test_desktop_packaging.py` retains native sidecar and locked graph coverage.
The `Release contract` PR/main workflow runs those isolated tests on Linux/macOS
without credentials or ATC startup. Run locally:

```sh
python -m pytest --noconftest tests/unit/test_release_signing.py tests/unit/test_desktop_packaging.py -q
ruff check scripts/release_build.py tests/unit/test_release_signing.py tests/unit/test_desktop_packaging.py
mypy --strict --config-file=/dev/null scripts/release_build.py
```

These are workflow-contract tests, **not a real notarized release**. Independent
review and merge belong to the parent. No tag, merge, release publication, old
release replacement or production agent restart is part of this implementation.
After review, ship only a **new unused tag**; never move/overwrite rc26. Require
both macOS jobs and Linux completion, then download the installers and repeat
signature/ticket/Gatekeeper verification plus unchanged-artifact native
startup/provider/Quit acceptance using isolated data and no stale backend.
Only then describe the downloaded installer as verified Apple-trusted and usable.

For deliberately local development only, Tauri's documented
`APPLE_SIGNING_IDENTITY=- bash scripts/build_app.sh ...` override can still produce
an explicitly untrusted experimental build. The release hook forcibly replaces
that override, so it is not a release fallback. Local Developer ID builds without
notarization credentials can still follow Tauri's warn/skip behavior; only the
release hook is the mandatory notarization/upload gate.
