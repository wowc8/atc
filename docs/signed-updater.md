# Signed in-app updater: ordinary button enabled on draft macOS branch

## Current delivery state

Decision [057](design_logs/057-updater-button.md) supersedes historical false-gate
statements below. Exact-source 8721b519 signed success and supervised rollback,
including operator-attested ordinary Quits/cold restart, are accepted prerequisites.
The draft now uses one native availability predicate for macOS prepare/install.
Settings Check downloads/verifies through native IPC; explicit candidate-bound
consent invokes the normal registered install transaction. There is no runtime
fixture bypass. All verification, custody, active-work and recovery refusals stay.

`packaged_update_fixture.py build --ordinary-apps` produces exact-source normal
main.rs apps for parent-operated test-only acceptance. The fixture run command
refuses these images. New source needs new reviewed artifacts; prior fixture
results do not prove ordinary UI acceptance. Populated normal restore, baseline
visuals, independent review, final CI and final notarized downloaded release/feed
acceptance remain pending. No usable production update or release is claimed.

### Historical integration contract (enablement statements superseded by 057)

A bounded draft now provides native-owned signed preparation/discard and a
build-checked final `Update::install` lifecycle seam. Installation remains gated
before shutdown pending actual signed-fixture acceptance. See
[activation handoff and exact remaining gates](../evidence/feedback-updater-activation.md).
This does not yet provide an enabled one-click updater. Native shell replacement
is implemented behind the guard and still requires current-source acceptance.

Settings and the update banner share on-demand public GitHub release discovery,
which never grants installation authority. The shared controller now retains the
native verified candidate ID/version and calls `updater_install_confirmed` only
from explicit confirmation when BOTH native availability and candidate
`install_enabled` permit it. Preparing/discarding invalidates prior confirmation;
committing consumes frontend custody before IPC and serializes competing actions.
Cancellation keeps preparation blocked until both discard and outstanding download
IPC replies settle. Consent explains that successful installation relaunches ATC;
the old controller stays locked after resolved install IPC and waits for native
relaunch without claiming new-image readiness. Rejected IPC clears candidate
custody and reports uncertainty. Neither frontend state nor IPC resolution counts
as signed installed acceptance.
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
crash-safe cross-shell continuation are implemented behind the unchanged guard;
actual installed signed-payload acceptance remains pending. The fixture test uses a disposable **ad-hoc** signed bundle, not the
updater key or a release. Both existing enablement flags remain false.

## Separate disposable acceptance executable

`cargo test --manifest-path src-tauri/Cargo.toml --locked --test
signed_update_acceptance -- --self-test` builds an explicit, nonshipping Cargo
integration executable. Ordinary Cargo/Tauri app builds do not link its commands,
root authority or fault injection. It includes the real desktop startup,
continuation and awaited Quit implementation, and invokes the same
`commit_prepared` transaction used AFTER the production command's false guard.
Neither a runtime environment flag nor a frontend argument enables shipping
installation. Normal shipping IPC still refuses before candidate consumption,
journal, fence or shutdown.

The target creates a private native-owned `/private/tmp/atc-signed-acceptance-*`
root only with explicit disposable consent. Both shells validate the exact
contained install/home roots, private ownership/modes and the controller's held
reservation. The normal backend/private channel and transferred canonical home
lease remain the sole runtime authority. An occupied selected ephemeral port is a
refusal; the driver never signals another process. The new shell receives real
continuation descriptors and actual frontend readiness; injected script does not
supply the frontend acknowledgement. Probe rejection for rollback is confined to
the test executable, after genuine signed installation, without altering the
production verifier or transaction.

`scripts/packaged_update_fixture.py build` now creates its own disposable bundles;
there is no external donor-app or frontend-dist input. It requires a full exact
`--reviewed-head` matching current HEAD and refuses tracked dirty state. This
argument identifies the intended reviewed input; it does not attest independent
review approval. Retained `source.tar` comes from `git archive` of that commit, so
untracked/ignored working files (including old build outputs) never enter it.
The extracted source, recipes and dependency locks are retained with the build.
Known generated directories and the historically tracked
`frontend/tsconfig.tsbuildinfo` cache are removed from the extracted build tree
before any recipe runs, while remaining preserved in the exact archive. They are
excluded from the source-only manifest and rebuilt; stale archived outputs cannot
seed the sidecar/frontend/shell build.

The controller invokes the existing `build_sidecar.sh`, `npm ci --ignore-scripts`
and established `npm run build` recipe there, then compiles each separate
`signed_update_acceptance` target with locked Cargo and config-only stable-version
and HTTPS-endpoint overlays. It assembles each bundle from those fresh shell and
sidecar outputs, never a preserved backend from another app. The frontend is
embedded by the acceptance shell build. The pinned public key,
`requireSignedVersion:true`, production guard source and transport policy remain
unchanged. Defaults are `0.1.1` -> `0.1.2`.

Preparation is unsigned by default and never executes an app, even describe.
Use the build interpreter that passes `scripts/check_sidecar_dependencies.py`:

```sh
python scripts/packaged_update_fixture.py build \
  --reviewed-head <full-reviewed-commit> \
  --build-python /private/tmp/atc-sol-package-venv/bin/python \
  --manifest-url https://<authorized-trusted-host>/<exact-manifest> \
  --output /private/tmp/atc-reviewed-unsigned
python scripts/packaged_update_fixture.py validate \
  --reviewed-head <full-reviewed-commit> \
  --build-root /private/tmp/atc-reviewed-unsigned
```

After independent review and existing signing authorization, repeat `build` in a
NEW private output directory with `--signing-identity '<authorized Developer ID
Application identity>'`. This explicitly invokes codesign and verifies the
Developer-ID hardened-runtime signatures. No updater private-key handling,
uploads, public feed promotion or notarization is added. The authorized artifact
owner must sign the exact candidate archive with its exact app-version and stage
manifest/payload using trusted HTTPS. No signed build or launch is authorized by
an unsigned preparation result.

`steps.json` records each actual argv, cwd, sanitized environment and completion;
failed steps retain their invocation and cannot issue a complete origin receipt.
The receipt binds the exact archive, extracted source inputs, frontend output,
retained shell/sidecar outputs, tool paths/identities/versions, installed Python
package versions, invocation logs, final bundles and archive. Source consistency
is checked after compilation and again by validation. Generated directories are
excluded from source comparison; all other added or changed sources refuse.

`validate` and `run` check this retained chain against the exact current commit
before donor consumption, codesign verification, describe, network or launch.
Stale HEADs, dirty tracked source, missing origin records, changed source/build
logs/outputs, arbitrary donor paths and old flat inventories refuse. `run` also
requires a signed build, exact candidate archive, matching embedded HTTPS endpoint,
and `--consent-disposable-signed-update`. Use `run --help` for paths, including
`--build-root`, baseline/candidate apps and inventories in that same retained root.
HTTPS redirects cannot downgrade to HTTP; manifest version, local archive bytes
and downloaded bytes must agree. Normal shipping images are rejected before
executing unknown CLI arguments. The updater verifies staged metadata/payload
and re-verifies during install.

This is local build-custody evidence from the reviewed producer and its private
owned output root, not a signed remote build attestation or hermetic/reproducible
build claim. Toolchains, installed Python dependencies, Cargo/npm registries and
the exclusive build owner remain trusted. Hashes preserve identities within that
observed build chain; a caller-written inventory or HEAD alone proves no origin.
Retain the entire build root and its logs. `origin_complete:true` means the build
chain completed; `complete:false` still means actual installed acceptance pending.

Success is observed in the NEW shell: new compiled version, generation 2, changed
backend generation/PID, matching instance, live private readiness, exact accepted
continuation/lease identity, old-shell exit, retained data and zero sessions/helper
runs. The controller samples lease exclusion before allowing commit, awaits normal
exact-PID native Quit, checks owned-path processes/listener/private tmux sockets,
using Unix socket connections rather than session counts. A live empty server
still blocks cleanup; only connection refusal establishes no listener on a retained
socket. Permission errors, timeouts and other ambiguous inspections abort completion.
It then separately cold-launches and quits the installed image. `run --rollback`
injects test-only installed-probe rejection and requires restored baseline bytes,
old-shell generation 3 readiness and ordinary cold restart. No old-webview
`installed` IPC completion is required. Evidence and roots remain retained on
uncertainty; no forced cleanup counts as success.

The update/rollback boundary and first ordinary Quit retain strict no-terminal-leak
assertions. The cold-start ordinary Quit defaults to an empty-terminal precondition;
zero database rows alone cannot establish that precondition. For a separate,
explicitly intended manual **Quit and leave work running** scenario, the controller
accepts `--cold-quit-leave-work-running`. This flag never selects or confirms UI.
Before requesting cold Quit it records private socket device/inode/UID, exact
server environment, server/process start observations, all panes and descendants.
After natural shell exit it inventories again, including previously attributed
processes even if their socket disappeared. Only unchanged, previously attributed
resources can be classified as intentionally retained; new or changed resources,
unattributed/sessionless live servers and inspection uncertainty fail closed.
Unexpected reparenting or command changes conservatively fail classification.
App/backend process, listener, ordinary completion and lease-release checks remain
mandatory. Observed inventories are bounded snapshots, not a guarantee of provider
continuation/reconnection or process identity beyond the observed start/argv data.
Operator cleanup is separately recorded and never converts failed acceptance into
success. Historical failed results remain unchanged. A controller-only correction
does not confer current-head installed acceptance on older immutable artifacts;
exact-source build validation remains strict and no guard is enabled by this case.

The old guard-rewriting/HTTP harness has been replaced and must not be recovered
as acceptance evidence. Target/controller unit checks and two compiled-version
probes are lower-level evidence only. Actual staged signed-app success and rollback
must be run and independently reviewed. Invalid/missing/wrong-key/wrong-version
signatures, cancellation, active/unknown work and the complete crash/timeout/I/O
matrix remain separate actual-app gates. Empty disabled-agent fixtures do not
prove populated-runtime pause persistence, portable restore, ordinary production
UI consent or final notarized downloaded-release acceptance. Both production
availability and install guards stay false until those prerequisites are met.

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
Keep installation unavailable until independent installed acceptance proves the
integrated authoritative admission/drain, complete owned process/DB shutdown,
exclusive home lease, checkpoint/rollback and paused generation-bound readiness. A generic healthy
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
