# 025 — Verify the final DMG, not a removed intermediate app

## Decision

The rc27 release failure occurs after DMG creation: the release hook tries to
verify `bundle/macos/ATC.app`, but Tauri's DMG-only bundling removes that
intermediate app. Notarization acceptance does not establish that the final
installer has passed our independent release gates.

Require exactly one DMG for the explicit native macOS target, verify its exact
Developer ID authority and Team ID and deep/strict signature, then mount it
read-only and verify `ATC.app` inside it. If a standalone app is retained, verify
it too; its absence is not a reason to skip any final-installer checks.

All existing app gates remain unchanged: deep/strict signatures and exact
identity/team on app, shell and sidecar; hardened runtime; exact reviewed
executable entitlements; stapled app ticket; and Gatekeeper execution assessment.
The pinned bundler staples the app, not a separate DMG ticket. **Superseded by
[decision 028](028-final-dmg-notarization.md): the hook now separately notarizes
and staples the final DMG and requires container Gatekeeper/stapler gates.** There is no
re-signing, quarantine removal, trust bypass, credential change or upload-policy
change. The build hook must return successfully before the action uploads assets.

## Failure handling

Tool failures include the operation, artifact path, exit code and a fixed safe
reason label. Arbitrary stdout/stderr is withheld, including credentials and CI
control sequences. Paths are represented with escaped control characters.

Detach runs in `finally`, including app rejection and ordinary cancellation.
A failed normal detach gets a forced retry. If both fail, fail the release and
retain cleanup context alongside the original trust rejection. Never recursively
remove a mountpoint: remove only the empty host directory once unmounted.
Detachment cannot be guaranteed against an OS refusal, SIGKILL or host loss;
these cases must not be described as a successful release. Hosted runners remain
disposable, as described in decision 024.

## Validation and handoff

The isolated release contracts cover DMG-only layouts for both native targets,
all existing trust gates, missing/ambiguous installers, retained standalone apps,
attach/detach failures, cancellation, safe diagnostics, and build/upload ordering.
They simulate Apple tool responses and do not establish real notarization or
Gatekeeper acceptance of a newly built installer.

Run:

```sh
python -m pytest --noconftest tests/unit/test_release_signing.py tests/unit/test_release_artifacts.py tests/unit/test_desktop_packaging.py -q
ruff check scripts/release_build.py tests/unit/test_release_signing.py tests/unit/test_release_artifacts.py tests/unit/test_desktop_packaging.py
ruff format --check scripts/release_build.py tests/unit/test_release_signing.py tests/unit/test_release_artifacts.py tests/unit/test_desktop_packaging.py
mypy --strict --config-file=/dev/null scripts/release_build.py
```

This fix opens a PR only: no merge, tag, release restart or publication. After
review/merge, require a fresh release build and independent downloaded-installer
trust and native startup/provider/Quit acceptance. Do not overwrite rc26 or rc27.
