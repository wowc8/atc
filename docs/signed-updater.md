# Signed in-app updater: unavailable until provisioned

## Current behavior

Settings → Application Updates checks public GitHub releases on demand, using
unauthenticated HTTPS requests (no PAT), bounded pagination and a timeout. Installed
version/channel comes from native package metadata. SemVer compares numeric
prerelease components, rejects downgrades/equal versions, keeps stable clients on
stable releases and permits prerelease clients to advance to stable. “Up to date”
means no newer **GitHub release on this channel**, not signed-delivery acceptance.
Network/rate-limit/native/invalid-version failures never claim up-to-date.

A shell-owned `UpdaterProvider` shares the controller between Settings and banner;
“Later” hides only the banner. There is no automatic release polling. The pinned
Rust updater is registered with **check-only** permission. Its configuration has an
empty public key and endpoint list because neither is provisioned; this is an
explicit unavailable configuration, not an example key or verification bypass.
Signature verification stays mandatory, with `requireSignedVersion: true`.
`createUpdaterArtifacts` stays false and install/download IPC is **not granted**.
`updater_availability.available` and frontend `canInstall` stay false even if a
metadata response reports an upgrade. Legacy install callbacks cannot install or
restart. The shared install control has an explicit ConfirmPopover boundary for
future enablement; no enabled install path is claimed in this slice.

The release workflow now validates all SemVer tag channels and passes a generated
version-only Tauri config override, so future packaged app metadata follows the
release tag rather than static `0.1.0`. This does not retrofit existing installs.
The development config/Cargo version remains `0.1.0`. Legacy installs reporting
`0.1.0` are stable-channel clients: they will not discover `0.1.0-rc.*` (older by
SemVer) or `1.0.0-rc.*` (prerelease channel), even if their original download was
labeled RC. A future stable release can be discovered; RC testing requires a
correctly versioned prerelease build. No tag-name or historical-release heuristic
silently changes the installed channel. Apple Developer ID signing and
notarization remain unchanged and are independent of updater signatures.

Backup and Restore exact short descriptions already landed on main in #357;
limitations remain in contextual details. This PR does not modify backend restore.

## Provisioning contract (requires authorized owner + reviewed follow-up PR)

1. The owner must authorize and provision a **dedicated Tauri updater signing key**
   outside this task. Never reuse an Apple API key/certificate, GitHub token, or an
   example key. Never commit/export/log private signing material. Only the public
   key belongs in reviewed `plugins.updater.pubkey` configuration. Establish key
   custody, backup and rotation/recovery policy before enabling delivery.
2. Provision CI secret **names** `TAURI_SIGNING_PRIVATE_KEY` and
   `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` (the latter only as required by the owner's
   chosen key protection). Pass values through the build-step environment only;
   require a nonempty private-key secret before artifact generation/upload. No
   updater credentials with these names were present in repository-secret-name
   inspection for this implementation; environment/org inheritance was not proven.
3. The compatible pinned `tauri-plugin-updater` Rust dependency, desktop
   registration and main-window check permission are present. Keep install/download
   permissions denied until the remaining gates pass. Any enablement must retain
   the plugin's mandatory signature verification; no unsigned/manual extraction
   fallback. Keep HTTPS certificate verification enabled and reject insecure endpoints.
4. Enable updater artifacts only together with this wiring and real key. Build
   native per-architecture updater payloads (macOS app tarballs, not a DMG passed
   to an updater). Each payload needs its matching `.sig`. Existing Developer ID,
   notarization, mounted-DMG checks must remain; additionally validate the actual
   updater payload's contained app and the updater signature before publication.
5. Publish an HTTPS Tauri v2 manifest containing exact `version`, `pub_date`, notes,
   and `platforms` entries (`darwin-aarch64`, `darwin-x86_64`, supported Linux targets)
   with immutable HTTPS artifact URLs and nonempty `signature` values. Publish
   manifests only after every referenced artifact/signature passed validation.
   Private release access must not embed a PAT in the app; use a public delivery
   surface or a separately reviewed authenticated delivery design.
6. Version must come from a validated release tag, not the current static `0.1.0`
   package/config default. Strip only the tag's leading `v`; synchronize native
   package/app version and manifest. Use SemVer comparison, never lexical or numeric
   coercion: `rc.10 > rc.9`, `1.0.0 > 1.0.0-rc.28`, equal/build-only differences are
   not upgrades, and downgrades are rejected. Any SemVer prerelease (alpha/beta/rc)
   is prerelease; a hyphen only in `+build-metadata` is not. Stable clients use a
   stable-only manifest; prerelease clients use an explicit prerelease channel
   that may advance to stable. Do not infer this from GitHub `/releases/latest`,
   which excludes prereleases. The release workflow now validates the tag and
   supplies its version/channel classification; publication of signed manifests
   with matching native metadata remains an enablement gate.
7. Implement separately visible check → download → install states, cancellation,
   stale-result/resource cleanup and retry. Never auto-install or relaunch on
   startup, timer, download completion, or a mere “available” flag. Require an
   explicit ConfirmPopover at installation explaining interruption. Before any
   replacement/restart, implement authoritative backend drain/active-work guards;
   unknown/active work blocks installation. A frontend session count is not an
   authoritative safety check. Restart must be a separate explicit user action
   after safe lifecycle coordination; do not kill or silently restart agents.
8. Required acceptance: invalid/missing/wrong-key signature rejects without install;
   missing secrets/public key/platform fail closed; stable/prerelease SemVer matrix;
   install cancellation and busy/unknown runtime guards; no timer restarts; real
   signed/notarized update on disposable installs of both supported Mac targets.
   Mock UI success is not real updater acceptance.

## Native maintenance protocol (bounded follow-up)

The native library now includes a single-use maintenance coordinator and the
actual desktop sidecar uses generation-checked owned-handle tracking. The protocol
requires fence → authoritative idle/drain → awaited owned shutdown → exclusive
home lease → rollback checkpoint → mutation → paused generation-specific restart
and readiness. Mutation/start/readiness failure stops the candidate before
rollback and validates a different fresh paused generation. Restore readiness also
requires persistent REVIEW MODE. A failed ownership handoff blocks without further
writes. Stale process receivers cannot clear a newer owned child or overwrite its
startup error.

**The production backend drain/lease/checkpoint/readiness adapter does not exist
in this slice.** `Unavailable` denies before mutation; generation bookkeeping is
not DB ownership or readiness. The public key/feed are still empty, updater
artifacts disabled, signatures mandatory, and install IPC not granted. No key was
generated/read/provisioned and no live backend or agent was restarted. See
[decision 031](design_logs/031-native-maintenance-lifecycle.md) for implementation,
trust boundary, failure policy, tests and concrete activation gates. Earlier
validation totals below describe the prior discovery slice, not this follow-up.

## Scope and evidence

This is release discovery plus a safe unavailable install boundary, **not a working
signed updater**. No key was generated, provisioned or read, no tag/release was
created, and no production process was restarted. Hook/panel tests enforce disabled
installation even when a native response claims availability. Request tests cover
credential omission, pagination, truncation and API failures. Native tests cover
channel classification.

Local validation for this slice:
- Full frontend suite: 36 files / 254 tests passed; React act/canvas warnings remain.
- `npm run build`: TypeScript and Vite passed; large-chunk warning remains.
- Changed frontend files: ESLint and Prettier passed.
- Packaging contracts: 6 unittest tests passed.
- Native library: 3 tests passed with locked/offline dependencies and
  `TAURI_CONFIG='{"bundle":{"externalBin":[]}}'` (test-only omission of the unbuilt
  backend sidecar). Frontend assets were built before native compilation.
- `cargo fmt --check` and `git diff --check` passed.

No installed-native/browser smoke, signed bundle build, real feed verification or
actual download/install was performed in this pass. The native test override is
not evidence of a distributable signed app; both Mac targets and authoritative
backend drain still require the separate acceptance work above.
