# Signed in-app updater: unavailable until provisioned

## Current behavior

Settings → Application Updates checks native **availability**, not a release feed.
It reports the installed native version/channel when the desktop command responds.
It never says “up to date” without checking a signed feed. Download/install is
disabled; legacy hook callers also fail closed. No polling, GitHub-token fallback,
installer execution, process restart, or backend/session lifecycle writes occur.
Browser mode explains that native delivery is required.

The native `updater_availability` command is deliberately hard-disabled. There is
no registered Rust updater plugin, updater key, endpoint, or updater permission;
`createUpdaterArtifacts` remains false. The former frontend-only plugin call and
automatic `relaunch()` were not a supported secure updater and have been removed.
Apple Developer ID signing/notarization is independent of Tauri updater signatures.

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
3. Pin a compatible `tauri-plugin-updater` Rust dependency, register it on desktop,
   and grant only the required updater commands to the main window. Use the
   plugin's mandatory signature verification; no unsigned/manual extraction fallback.
   Keep HTTPS certificate verification enabled and reject insecure endpoints.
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
   which excludes prereleases. Current release workflow only labels `-rc` tags;
   general channel publication/version synchronization remain enablement gates.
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

## Scope and evidence

This is the safe unavailable slice, **not a working signed updater**. No key was
generated, provisioned or read, no tag/release was created, and no production
process was restarted. Focused hook/panel tests enforce unavailable behavior even
when a native response claims availability. Native tests cover channel classification.
