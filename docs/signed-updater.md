# Signed in-app updater: candidate artifacts wired, installation guarded

## Current delivery state

A bounded draft now provides native-owned signed preparation/discard and a
build-checked final `Update::install` lifecycle seam. Installation remains gated
before shutdown pending actual signed-fixture acceptance. See
[activation handoff and exact remaining gates](../evidence/feedback-updater-activation.md).
This does not yet provide an enabled one-click updater or shell restart.

Settings and the update banner share on-demand public GitHub release discovery,
which never grants installation authority. The shared controller now retains the
native verified candidate ID/version and calls `updater_install_confirmed` only
from explicit confirmation when BOTH native availability and candidate
`install_enabled` permit it. Preparing/discarding invalidates prior confirmation;
committing consumes frontend custody before IPC and serializes competing actions.
Settings does not require unrelated public release metadata; the banner additionally
requires its displayed version to match the signed candidate. The existing native
Tauri updater plugin retains **check-only** frontend permission: no frontend plugin
install/download or relaunch call is used.

Native `updater_availability.available` and `SIGNED_FIXTURE_ACCEPTED` remain false,
so current production installation is still unavailable. This caller integration
does not claim signed-fixture acceptance, shell replacement/version refresh, or
installed-native lifecycle validation. Failed/uncertain install IPC never promises
unchanged files, replays the mutation, or automatically resumes agents.

Dedicated updater signing provisioning is complete. The reviewed public key in
`plugins.updater.pubkey` has minisign key ID `62878E407F561D75` and decoded public
record SHA-256 `a27339e1b13167a3ea78d8d238b78a9772a9dcdd43b627b00bcb540b3eb357d9`.
Never regenerate/rotate it during integration. Custody/private backup remains
outside Git and outside this implementation. Existing repository secrets
`TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` are mapped
only to the release build environment; missing/empty secrets stop the build.
Neither values nor private-key paths belong in source, arguments or logs.
`requireSignedVersion: true` stays mandatory, alongside HTTPS verification.
Apple signing/notarization and updater signing are separate trust gates.

## Installed-bundle acceptance inside the native transaction

On macOS, preparation now pins the updater builder's native executable-derived installation
root alongside the retained Update/verified bytes. Before maintenance intent or
backend fencing, commit requires that root to match the adapter's complete-bundle
checkpoint source. After the pinned plugin re-verifies and installs the same bytes,
macOS deep/strict code-signature verification and exact
`CFBundleShortVersionString` equality with the verified candidate version run
inside Lifecycle Applying, under the retained lease and checkpoint. The caller
then launches the installed bundle's canonical, contained `CFBundleExecutable`
in pre-startup `--atc-update-shell-probe` mode with a cleared environment. A
bounded, awaited child must return protocol1, runtime_started=false and the exact
verified candidate version from the NEW image's embedded Tauri context (including
release version overrides, not Cargo's development version or the disk plist).
No Tauri setup, HOME selection, backend or webview starts in this mode. Malformed
probe arguments exit2 without startup. Only success can reach paused backend
restart/readiness; any probe failure enters the existing checkpoint rollback.
This proves executable load/version readiness, NOT runtime readiness or transfer.
Tool invocations are native fixed paths, bounded and awaited using exact-child
ownership, without private signing-key access or a webview override.

This is an additional production-invoked acceptance gate, not shell replacement
completion. Deep/strict validity alone does not establish Developer-ID identity or
notarization. Shell relaunch/ownership transfer, refreshed webview/native version,
crash-safe cross-shell continuation and installed signed-payload acceptance remain
unfinished. The fixture test uses a disposable **ad-hoc** signed bundle, not the
updater key or a release. Both existing enablement flags remain false.

## Candidate build path

The established Release workflow now:

1. Validates a v-prefixed SemVer tag using `scripts/prepare_release.py`. A generated
   override synchronizes native version and updater channel; checked-in development
   version stays `0.1.0`. All prerelease identifiers, not just RC, select prerelease.
2. Builds signed updater artifacts with the existing Tauri bundler. macOS requests
   `app,dmg`, retaining notarized app tarballs **and** the existing installer path.
   Linux uses native AppImage updater payloads (not debs or DMGs).
3. Preserves the existing Developer ID/notarization/stapling/DMG gates.
   `verify_updater_payload.py` separately verifies the actual macOS tarball's
   minisign signature before private data-filtered extraction, exact app version,
   contained app/shell/sidecar Apple trust and both executable architectures.
4. Uploads to a **draft** release. Explicit deterministic names are
   `ATC_<version>_darwin_aarch64.app.tar.gz`,
   `ATC_<version>_darwin_x64.app.tar.gz`, and
   `ATC_<version>_linux_amd64.AppImage`, each with `.sig`.
5. Only after the entire build matrix succeeds, downloads the uploaded payloads
   and signatures, verifies all three with the established `minisign` executable
   against the public key and requires exact trusted-comment version binding.
   `updater_feed.py` then attaches `updater-candidate.json` to the draft. The
   action's incremental `latest.json` generation is disabled, preventing partial
   matrix overwrite/races. A draft candidate's epoch timestamp is a placeholder,
   not a publication claim; promotion regenerates it from actual publication time.

Draft creation does **not** publish a usable update or establish native install
acceptance. No release/tag/build or signing operation was triggered by this PR.

## Explicit post-acceptance channel publication

Before first use, configure required independent reviewers for GitHub environment
`updater-publication`. Merely naming an environment does not configure protection.
Complete integrated lifecycle/restore/native acceptance and review before manually
publishing the candidate release; do not publish now. Then dispatch
`publish-updater-feed.yml` **from main**, supplying the already-public release tag
and the exact 40-character accepted tag commit as `acceptance_commit`.

The workflow rejects draft releases, incorrect tag/SHA/channel, commits not in
main, and lack of a successful Release push workflow. It downloads the candidate
and all payload/signature pairs, re-verifies signatures/version binding, regenerates
the complete manifest, and fast-forward pushes the channel files to `updater-feed`.
It never publishes releases, runs installers, restarts ATC, or reads private keys.
No force push, automatic trigger, PAT in the app or unsigned fallback exists.

Public HTTPS endpoints configured in the app are:
- Stable: `https://raw.githubusercontent.com/wowc8/atc/updater-feed/stable.json`
- Prerelease: `https://raw.githubusercontent.com/wowc8/atc/updater-feed/prerelease.json`

The branch/files intentionally do not exist until accepted publication; 404 is an
unavailable feed, not “up to date.” Stable releases advance both feeds; any
prerelease advances only prerelease. Per-channel SemVer comparison prevents
regression: `rc.10 > rc.9`, stable outranks the same version's prerelease, and
equal/build-only differences never overwrite a channel. Concurrent dispatches are
serialized; an unexpected writer fails the ordinary fast-forward push. Artifact
URLs bind exact versioned release tags/names, never `/latest` installer URLs.
Do not mutate accepted release assets or tags. Installed legacy `0.1.0` clients
remain stable-channel; a historically RC-labeled download cannot override native
SemVer. They cannot discover older `0.1.0-rc.*` releases.

Preparation reports fixed native failure categories without exposing raw plugin
errors. A missing/non-successful feed is **unavailable**, never up to date or a
signature failure; malformed feed metadata, transport failure and absent platform
are distinct. Only failure of the pinned payload verifier reports signature
verification failure. Unknown failures retain a generic preparation error and
clear frontend candidate custody. No error category grants install authority.

For the first stable update from an installed `0.1.0`, publish an independently
accepted stable version greater than `0.1.0` through the protected publication
workflow. An RC label on an installer does not change its embedded native version
or move a stable client to the prerelease channel. Do not repoint stable clients
to prerelease or bypass signed-fixture acceptance to make a candidate discoverable.

## Remaining activation and acceptance gates

This is real release/config/feed plumbing, **not a working one-click updater**.
Keep installation unavailable until the maintenance owner integrates authoritative
admission/drain, complete owned process/DB shutdown, exclusive home lease,
checkpoint/rollback and paused generation-bound readiness. A generic healthy
listener or frontend session count is not enough. Restore must retain persistent
REVIEW MODE and must not resume transplanted runtime identities.

Required installed-app acceptance remains: invalid/missing/wrong-key signature
rejection; missing secret/key/platform fail-closed; stable/prerelease selection;
explicit ConfirmPopover consent; cancellation; active work blocks installation;
unknown work blocks installation; safe rollback and verified new generation;
actual published signed/notarized updater installation on disposable supported Mac
builds; downloaded installer trust, meaningful native UI and normal Quit cleanup.
No live agents or production homes may be interrupted to prove these gates.

The packaging suite executes in Release contract CI on Linux and macOS. Local
synthetic/mocked verification proves contracts, not a real signed payload, Apple
notarization, feed publication, downloaded updater or installed-native acceptance.
