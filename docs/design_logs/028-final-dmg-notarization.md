# 028 — Notarize and gate the final signed DMG

## Evidence and root cause

The preserved rc29 downloaded arm64 installer report, trust.json, and recovery
verification show a valid signed DMG without a stapled ticket (stapler exit 65),
rejected by Gatekeeper open assessment (exit 3, Unnotarized Developer ID).
Its contained app passed app stapler and Gatekeeper execute checks. Existing
native startup/navigation/Quit evidence remains valid and is not rerun here.
The previous hook incorrectly treated app notarization as sufficient for the
container. This decision supersedes that omission in decision 025.

## Release order and failure policy

1. Tauri builds, signs, notarizes and staples the app, then creates/signs the DMG.
2. Resolve exactly one final DMG for the explicit arm64 or Intel native target.
3. Verify the DMG's exact Developer ID/team and strict signature.
4. Submit that DMG using `xcrun notarytool submit`, the existing ephemeral API
   key, `--wait --timeout 20m --output-format json`. An outer 1260-second process
   timeout bounds hangs. Require a JSON object with status exactly `Accepted`.
5. Staple the final DMG. No further packaging/re-signing follows stapling.
6. Independently verify the final DMG signature, `xcrun stapler validate`, and
   `spctl --assess --type open --context context:primary-signature --verbose=4`.
7. Retain all existing app/shell/sidecar identity, runtime, entitlement, ticket
   and execute-assessment gates inside the read-only installer. Always detach.
8. Only a successful hook permits tauri-action asset discovery and upload.

Invalid/pending/malformed responses, tool failures, timeouts, stapling failure,
and container assessment rejection stop publication. Authentication arguments,
exception command lines, and arbitrary notarization output are never printed.
The private key remains a mode-0600 ephemeral file, removed on success, failure,
and ordinary cancellation; existing always-run cleanup remains unchanged.
No secrets, entitlements, host security settings, or Apple agreements are changed.
No quarantine removal or security bypass is introduced.

## Validation and rollout boundary

Mocked Apple-command tests cover both targets, the rc29 container-only failures,
notarization response/failure cases, timeout, stapling failure, build → container
notarization → independent verification ordering, redaction, key cleanup and
existing contained-app/attachment cleanup contracts. The new container rejection
regressions first failed against unchanged production code on both targets.
Run the release-contract workflow's three isolated pytest files, targeted Ruff,
and strict mypy on scripts/release_build.py.

This is source remediation only, delivered as an open PR for independent review.
Do not merge, tag, trigger a release, modify rc29 or mutate its preserved artifact
as part of this change. After review and authorized merge, the parent must choose
a new release tag, verify real Apple acceptance and download-back DMG stapler and
Gatekeeper gates independently for each architecture. Mocks do not prove Apple
service acceptance or first-open behavior. The separate owned-idle-tmux cleanup
finding from native acceptance is not repaired by this packaging change.
