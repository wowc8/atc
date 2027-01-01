# Architecture

> System architecture reference — single source of truth for ATC's structure.

Settings shows the read-only backend address from the endpoint initialized before
React mounts (the browser origin for same-origin proxy clients). The address is
not a connectivity assertion; Settings does not display an unconditional Connected
indicator or select a separate backend endpoint.

## Explicit startup reconciliation (review and packaged acceptance pending)

The macOS-only startup reconciliation CLI adds explicit arm → OS reboot →
reconcile for the exact protocol-1 runtime-death intent with generation 1 and
unavailable checkpoint. An unchanged host, positively changed OS boot-session
UUID, exact home/intent binding and a freshly exclusive canonical lease are all
required. Logs, marker contents and an available lease alone never prove exit.
It archives the original intent and durably pauses automatic agents before
second-blocker cleanup; no DB repair, process adoption or automatic replay occurs.
Native lock preflight runs before child reservation but never replaces backend
lease admission. Historical markers still block ordinary startup. See the
[startup reconciliation runbook](startup-reconciliation.md) for consent, refusal,
interruption and outstanding real-reboot/packaged acceptance gates.

## Leader runtime status after paused recovery

The manager detail API projects historical planning/managing state through bounded,
read-only provider inspection even when `agents_paused` skips reconnect/cleanup.
Unavailable bindings display idle (Start); inspection uncertainty displays error,
not a false running claim. `persisted_status`, `runtime_status`, and `agents_paused`
retain the distinction. An unowned Codex pane is unknown, not a current-generation
Leader. Neither a missing binding nor a stale pane ID proves historical process
exit. No records or recovery markers are repaired/deleted by this projection.
The console suppresses automatic start for paused/historical unavailable Leaders.
It also requires a resolved Leader inventory with explicit `agents_paused=false`:
project metadata arrives before the bounded manager inspection, so an undefined
Leader cannot authorize automatic work. A new/missing Leader still has manual Start.
Explicit Start rechecks availability before reusing an active DB session, preserves
historical rows, and refuses replacement when inspection is unknown. Kickoff
acknowledgment semantics are unchanged.

Ace lists use the same read-only provider-bound inspection (at most eight concurrent
inspections, each bounded to three seconds). Historical status is returned separately
as `persisted_status`; unavailable active bindings project `disconnected`, uncertainty
projects `error`. The list and console show Recovery required / Inspect runtime rather
than false Stop or unsafe Start controls. Verified live Aces retain their controls,
including while automatic agents are paused. Ace Start is instruction delivery to an
existing runtime, not a respawn operation: it freshly verifies availability before any
status write and refuses unavailable/unknown bindings without spawning or resuming.
No polling intermediate state is emitted. Leader Start also inspects error/disconnected
rows and previous-provider bindings; unknown bindings or a still-live old provider
cannot trigger replacement. This is availability, not proof of historical process exit.

## Ordinary signed updater button (draft acceptance pending)

Decision [057](design_logs/057-updater-button.md) supersedes the historical false
fixture guards described below. Accepted exact-source signed success and
supervised rollback authorize the macOS fixture prerequisite. Availability,
prepared permission and install admission share one native predicate. Settings
Check starts signed download/verification alongside public discovery; only
explicit candidate-bound confirmation calls the registered production install
command. All native lifecycle/signature/custody/recovery refusals remain. Matching
ordinary main.rs artifacts and parent-operated button acceptance are required;
fixture receipts do not establish UI or release acceptance.

### Earlier integration history (guard statements below are superseded by 057)

The controller keeps prepare admission closed until both cancellation and its
outstanding download IPC settle, in either order, including cancellation failure.
Late preparation replies cannot revive a discarded candidate. Explicit consent
discloses the native relaunch implemented by the continuation below. A resolved
install IPC keeps the old controller locked awaiting native relaunch; it cannot
prove new-image readiness or re-enable prepare/discard/install. A rejected IPC
clears local candidate custody and reports uncertainty without retry or auto-resume.
These frontend contracts are transport-mocked tests, not installed acceptance.

The shared updater controller retains native verified candidate identity/version
and passes that exact ID to registered `updater_install_confirmed` only after
explicit confirmation. Both native availability and per-candidate install
permission are required; public GitHub metadata never authorizes installation.
Preparation/discard invalidates old confirmations and commit consumes frontend
custody before IPC, serializing prepare/cancel/install without replacing native
lifecycle authority. Settings needs no unrelated release-discovery result; the
banner must match its displayed release to the candidate. The native acceptance
flag and availability remain false. Real signed installed-app acceptance, shell
replacement/version refresh and independent review remain unfinished; no frontend
plugin install/relaunch, auto-retry or auto-resume is introduced. See
[signed updater](signed-updater.md) for the remaining production gates. Native
preparation now pins the plugin installation root; confirmed commit requires the
same complete-bundle checkpoint target before any maintenance mutation. After
installation, deep/strict macOS bundle validation and exact installed version
acceptance execute inside Lifecycle Applying before paused restart. A subsequent
bounded launch of the NEW installed executable in pre-startup probe mode requires
its embedded Tauri version to match the verified candidate, without HOME access,
Tauri setup or runtime ownership. This respects release version overrides. Failure
uses the existing rollback path; neither this executable readiness receipt nor a
backend restart replaces the running shell, transfers custody or refreshes the
webview/version. See decisions 049 and 050.

The production confirmed updater now uses `Lifecycle::execute_with_continuation`:
its callback receives the retained adapter and exact candidate generation after
paused backend readiness, but before `finish` can transfer custody or activate.
Continuation failure goes through exact-candidate stop and checkpoint rollback;
rollback startup does not replay the new-image continuation. The production
`NativeAdapter::continue_installed_shell` validates the in-process transaction,
retained lease and update intent. The accepted installed executable now uses a
reserved live-channel entrypoint into Tauri, not ordinary fresh-backend startup.
The old shell retains its exact installed-shell child and anonymous channel. It
first reaps the warm backend candidate; the new shell then spawns and retains its
own backend child/private transport under the same inherited canonical lease.
Backend instance/native generation, paused/fenced state, installed image/version
and a mounted frontend acknowledgement are required before final commit. The new
shell rechecks backend readiness at live commit and waits for kernel-observed
old-shell exit before ledger attachment/activation; it never adopts a sibling's
`Child`. Commit uncertainty retains custody and the durable startup blocker.
Precommit abort requires backend child/group cleanup and awaited shell exit before
rollback. Synced records are evidence only, never replay authority. Postactivation
runtime death observation and graceful quit use the new shell's actual child.
Both existing enablement guards remain false: compile and disposable protocol/
backend tests do not establish signed installed-app or GUI acceptance. See
 decisions 051 and 052.

The explicit Cargo `signed_update_acceptance` integration executable now reuses
that same verified-candidate transaction, desktop command handler, startup,
continuation and awaited Quit. Its root validation, consent, fault injection and
additional commands compile only in the test target. The shipping command still
runs its unchanged false guard before calling the shared transaction; no runtime
switch enables installation. The replacement packaged controller requires two
genuine embedded versions and HTTPS-staged exact signed bytes, observes NEW-shell
readiness/old-shell exit, and retains uncertainty. This is acceptance infrastructure,
not actual signed install, portable restore, production UI or release acceptance.
See [decision 053](design_logs/053-nonshipping-signed-update-acceptance.md) and
[signed updater](signed-updater.md) for the remaining gates.

The nonshipping acceptance script persists the original install error before
requesting optional backend status. A stopped backend can make that status query
fail; its separate diagnostic receipt never replaces the install reason. Bundle
checkpoint errors retain fixed source-signature, source-graph, copy, source-recheck,
source-changed, saved-graph, saved-graph-mismatch or saved-signature stage codes.
No paths, metadata values or command output enter these errors. All metadata/graph
and signature equality checks and existing timeout bounds remain mandatory.
An incomplete checkpoint remains retained and blocks mutation; stage diagnostics
do not authorize retry, adoption, enablement or release.

The packaged rollback controller consumes the original install-error receipt and
the separate owner-bound status diagnostic. Missing or failed status refuses
acceptance; generation 3, restored version, unchanged instance, fresh backend
generation/PID and cleared pending state must be positively validated before
normal Quit and cold restart. A diagnostic receipt alone is not rollback acceptance.
The controller retains each ordinary menu Quit attempt in `result.json`, including
the exact PID, phase, timestamps and lossless command output. A failed menu command
also samples the already registered kernel exit event without waiting or retrying;
even an observed exit cannot turn that command failure into acceptance. Missing
historical command output cannot be reconstructed by these diagnostics.
Restore bundle staging now rechecks the actual saved-source graph and strict/deep
signature after copying, then independently verifies the pending destination
against the original retained graph and signature. Failure retains the pending
blocker before any live replacement. These checks do not establish general
concurrent-source safety or OS-managed metadata portability.

The bundle copier exclusively reserves its destination root before `ditto`.
Because `ditto` leaves metadata of existing directories unchanged, a supported
macOS `copyfile(COPYFILE_METADATA | COPYFILE_NOFOLLOW)` call copies root metadata
after the tree copy and before timestamp restoration and sync. Native errors
remain failures, and the complete source-before/source-after/saved graph checks
remain mandatory. Synthetic root xattr/ACL/mode regressions demonstrate this
correction; they do not establish portability of OS-managed `com.apple.macl` or
the historical timing of a missing attribute. A protected or nonportable metadata
mismatch still blocks checkpoint completion and maintenance mutation. Supporting
such a bundle requires an independently reviewed, OS-supported recovery design;
metadata exclusion or forcing a denied write is not an accepted substitute.

## Current Settings activation integration (local, pending independent acceptance)

The staged Settings wizard now reviews an artifact/mapping-bound activation plan,
requires fresh explicit consent, reserves that exact plan, and invokes registered
`recovery_activate_confirmed` IPC. The command serializes against restricted review
and uses the existing native owner's composed stage/activate transaction. This
transfers the retained destination into the authoritative desktop ledger, commits
selected-home routing, and obtains private activation acknowledgement without
resuming agents. Cancellation before reservation performs no native mutation;
uncertain reservation/acknowledgement is never automatically retried. Browser-only
clients cannot reserve activation. The existing `native-recovery-transaction`
query is marked stale at activation start and reconciled after success or error.
Settings hides cached custody while activation/reconciliation is pending, and
shows a failed status read rather than presenting the old source as current.
Cancellation does not invalidate status or reserve activation. These are frontend
freshness rules, not native recovery authority or runtime acceptance.
Frontend mocks, composed native fixtures and
Tauri compilation are separate evidence scopes, not installed-product acceptance.
The Backup panel distinguishes disabled in-place overwrite from the staged
review/consented desktop activation workflow. Its concise Backup/Restore
summaries are unchanged. Details retain external-file/running-session limitations,
paused activation, exact-custody rollback and the absence of general lost-custody
crash recovery; the restricted fresh-source CLI is not a Settings action.

Lost-custody reconciliation remains incomplete for homes with retained runtime
identities. A restricted explicit offline escape hatch now prepares a NEW paused
home from a preserved pre-restore database only when source, destination and
checkpoint have zero session/helper rows and both original leases are freshly
exclusive. It preserves all original routing, intent and cleanup blockers, never
adopts unknown processes and never automatically starts/selects a home. See
[fresh-source recovery](fresh_source_recovery.md) for invocation and refusal limits.
Normal startup loads the new home's durable pause policy before services start.
The normal Tower status contract also suppresses `auto_start_allowed` while
paused, even with Tower enabled and auto-start configured. Frontend automatic
start consumes this authoritative permission; explicit manual Start remains
available and does not clear the durable pause policy.
The CLI/factory path remains separate from desktop selection. The restricted
Settings/startup surface now adds explicit prepare/select and separately consented
relaunch, guarded by an empty native child ledger, durable one-attempt reservation,
a bounded sidecar worker, exclusive selection publication and startup resolver.
It preserves original-home blockers and refuses all session/helper rows. The
private desktop store must be disjoint from the original homes. Legacy sources
rooted at the entire user home can select a durable external store in the shared
Settings/startup recovery form. Registered `recovery_fresh_store_configure_confirmed`
persists a write-once, private `launch-preferences/fresh-store.json` under the
existing desktop app-data path, bound to the desktop anchor and store device/inode.
This explicit settings write is inside the user home; it does not alter backend
config, original routing or recovery blockers. The store must already exist, be
empty, canonical/private/user-owned. No uncertain existing entries or earlier
default-store state are adopted or migrated. Startup, preparation and relaunch
read the same preference before creating default store directories. Missing media,
invalid preferences, replaced directories and conflicting environment overrides
fail closed. With no saved preference, the existing `ATC_FRESH_RECOVERY_STORE`
override remains supported and is validated before app-data creation. Only a validated fresh selection launches its new
backend child with HOME equal to its fresh runtime home, isolating config/provider
home discovery and satisfying unchanged normal-home guards without admitting any
old marker. Desktop anchor and ordinary startup HOME remain unchanged. Selection
is not migrated and original blockers,
exclusive leases and empty-runtime checks are unchanged. This is NOT general
desktop crash recovery or packaged/real-IPC acceptance; see the runbook for retained
uncertainty and operator launch requirements.

The startup error
screen now mounts native status and the same explicit retained-source rollback
surface as Settings, without needing a healthy backend. With exact live custody,
explicit consent plus operation/transaction IDs invokes the existing guarded
candidate stop → fresh paused source restart → source rollback commit. Unknown or
poisoned ownership exposes no action; native guards remain authoritative even when
status appears eligible. An uncertain rollback is not replayed. The activation UI
preserves the returned reservation IDs for this explicit continuation.
Read-only status is not recovery authority; abort/source-rollback helpers require
retained live custody. After a desktop crash or destination transfer, the surface
still refuses mutation; usable lost-custody reconciliation is NOT delivered.
No marker-based process adoption, automatic retry, or agent auto-resume is allowed.
The historical preparation milestones below describe their original narrower scope;
the current composed Settings path supersedes their “not exposed” statements.

Restored-home activation preparation is an unfinished backend/native integration;
ordinary Settings now queries read-only native recovery status on mount and explicit
refresh. Missing/poisoned native ownership, startup errors and uncertain source
transaction evidence remain fail-closed; this status never authorizes replay,
process adoption, activation or agent resume. It is not lost-custody recovery.
The ordinary consent/cancel activation transaction and crash reconciliation still
require implementation before enabling activation.
see [decision 028](design_logs/028-restored-home-activation-preparation.md). Its
durable consent reservation deliberately blocks review/restart until the future
native recovery transaction resolves it. It does not enable normal activation.
A separate offline normal-generation database can now be materialized from exact
prepared consent under two offline leases; see [decision 029](design_logs/029-restored-normal-generation.md).

The populated restored-generation policy is specified in
[decision 054](design_logs/054-populated-restored-generation-policy.md). Running
QA/memory runs become failed/error in the separate copy; completed histories,
operation receipts and machine-owned ingestion high-water marks remain history.
Paused/replacement startup suppresses Codex usage polling and memory cron as well
as the existing automatic Tower/reconnect paths. DB runtime config is excluded
and YAML is not copied. This offline regression is separate from installed
activation acceptance and populated lost-custody journal recovery.

It persists disconnected/interrupted work without changing the staged rollback
artifacts, but retains startup blockers and does not yet start or select a normal
runtime. Native live-source custody, routing and ordinary UI acceptance remain open.
The production native caller now invokes this offline transform through the selected
sidecar's private generation-worker dispatch; see [decision 030](design_logs/030-native-restored-generation-caller.md).
Its receipt still reports runtime disabled and it does not perform live activation.
The trusted native source-custody continuation now joins generation materialization
to the existing source fence/drain/graceful stop, retained lease, ledger group-exit
proof and complete checkpoint; see [decision 031](design_logs/031-restored-activation-source-custody.md).
It preflights exact ledger/child/group coherence and rollback-generation capacity,
and syncs a cross-home transaction binding before source fencing/shutdown. The
pre-binding materialization window still requires manual crash reconciliation.
It is not exposed to Settings. An internal composed destination continuation now
reacquires the canonical destination lease, revalidates artifacts in the selected
private normal factory, and uses existing normal paused replacement/readiness with
exact restored identity; see [decision 032](design_logs/032-restored-destination-candidate.md).
This source is not end-to-end accepted. The existing candidate continuation now
persists exact paused destination readiness before reporting success; see
[decision 037](design_logs/037-restored-destination-ready-checkpoint.md). That
receipt is not selection, activation or crash-replay authority. Destination
selection, desktop transfer, activation and full rollback/crash recovery remain
unfinished. Explicit native
candidate abort now uses the retained destination's existing exact-child/group
cleanup, preserves source files and both leases, and journals stop-pending/aborted
progress; see [decision 033](design_logs/033-restored-candidate-abort.md).
It does not restart the source or recover lost process custody after a crash.
An additional explicit internal continuation can now stop the retained destination
and start the untouched source paused at its reserved fresh rollback generation;
see [decision 035](design_logs/035-restored-source-paused-restart.md). It preserves
both leases, blockers and checkpoint, never auto-replays a failed attempt and does
not commit desktop ownership, select a home or unfence admission. Local behavioral
acceptance remains separate from source compilation.
Native cleanup success fixtures retain an external waiter for each additional
process-group member: killing a shell and its grandchild together can leave an
orphan zombie pending host init/launchd reaping. Production still requires exact
child reaping **and** whole-group absence; an unreaped group member must fail
closed, even after its exit. Tests cover that refusal followed by external reaping
and successful retry, without extending cleanup deadlines.

The private paused destination factory now accepts an exact live dual-root
construction capability from its retained native source owner; see
[decision 038](design_logs/038-dual-root-destination-construction.md). This admits
only the matching source intent during construction, never cleanup markers,
ordinary startup, selection, activation, or automatic agent resume.

## Overview

For a faster visual map of the current services/classes and how they connect, start with [`docs/service_model.md`](service_model.md). It includes a rendered diagram image at [`docs/assets/atc-service-model.png`](assets/atc-service-model.png).

ATC is a hierarchical AI orchestration platform with a four-tier chain of command:

```
User → Tower → Leader → Ace
```

- **Tower** (singleton): receives goals, spawns Leaders, monitors aggregate resources and concurrency
- **Leader** (one per project): owns context, decomposes goals into task graphs, spawns and manages Aces
- **Ace** (many per project): task-scoped Claude Code session, executes work, reports via hooks

## Expanded terminal presentation ownership

The persistent frontend shell owns `TerminalWorkspaceProvider`, a channel-keyed
pool of actual xterm/socket owners. Embedded and expanded `TerminalSlot`s are
destinations, not independent terminal instances: a stable host moves between
them and off-screen parking. The original route remains mounted/inert while
expanded. ResizeObserver refits the moved terminal; expansion does not request
replacement history or invoke provider/session lifecycle operations.

Pool lifetime follows visited retained records, not every session ever seen:
retained/stopped Aces keep history until record deletion or app-shell teardown;
deleted projects/Aces and superseded Tower/Leader identities dispose owners.
Provider-specific mechanics stay in existing adapters/hooks. Project selection
uses TanStack Query to refresh `/projects/{id}/manager` and `/aces`, then a scoped
reducer update; global polling and WebSocket updates remain in AppContext. Failed
inventory reads retain previous records rather than masquerading as deletion.
Both refresh paths independently accept successful Ace/manager reads and normalize
manager HTTP 404 to absence. Independent Ace/Leader last-applied request watermarks
allow overlapping polls to progress without accepting out-of-order regressions.
Each request captures live per-entity revisions/tombstones: changed entities are
preserved while unchanged records are merged/deleted. Leader revisions are
independent of Ace activity, and inventory completions do not advance live
revisions. Project membership revisions also reject pre-removal requests after
recreation. These guards protect new identities and pooled terminal/history owners
without discarding unrelated inventory progress. Fresh successful
inventories remain authoritative for deletion; cached query data is not replayed.
See [decision 021](design_logs/021-expanded-terminal-workspace.md) for lifetime,
accessibility, retention limits and deterministic browser acceptance scope.
All role terminals require an intentional inside pointer click before accepting
xterm input; outside interaction and host moves revoke activation. Wheel input
stays within the terminal even while typing is inactive. Initial asynchronous
history hydration lands at the latest prompt; subsequent output/reconnect and
expanded restore preserve manual scroll anchors. These are shared hook/CSS
contracts, not backend/session lifecycle changes. See
[decision 023](design_logs/023-terminal-pointer-activation.md).

## Normal updater replacement — recovered draft, not enabled

Ordinary Python/CLI/frozen startup still rejects unresolved native-home and
runtime-home maintenance intent before configuration/resources. A restricted
replacement factory path first validates the inherited canonical lease descriptor,
already-retained exclusive flock and exact signed-update candidate/rollback native
generation. Only that validated lease admits its own home marker; unrelated HOME
intent, review/staging homes and cleanup-pending blockers remain refused. The
validated lease is explicitly passed through repeated pre-resource checks, never
inferred from owner environment alone. Intent is not removed or rewritten, and
the replacement remains fenced through the existing private activation protocol.

The normal-server diagnostic port preflight uses the same SO_REUSEADDR policy as
Uvicorn, avoiding a false competing-owner refusal from an orderly shutdown's TCP
TIME_WAIT. It does not reserve the port or bypass actual live-listener refusal;
the server bind remains authoritative.

The `sol/normal-runtime-handoff` draft extends the private native adapter with a
selected normal-server command and shared desktop runtime ledger. Signed-update
candidates inherit a duplicate of the retained canonical home lease, start with
admission fenced and automatic agent startup/reconnect suppressed, report readiness
on the private generation-bound channel, and transfer their exact child/process
group into the desktop ledger. Candidate-startup failure is exercised through
checkpoint restoration and a fresh rollback generation. Restore continues through
the restricted paused/review candidate path, not this normal-server path.

This is **not an accepted or enabled updater**. The signed-fixture gate remains
false. Normal finish now verifies the stopped-old prerequisite inside the ledger,
retains candidate ownership on transfer/group errors, transfers the ledger while
fenced, and syncs a generation-bound commit receipt before private activation. The
maintenance intent remains a startup crash blocker through activation and is cleared
only after acknowledgement. Partial finish never triggers automatic rollback;
recovery requires explicit inspection. Fault tests cover stale stop, uncertain
group/ledger ownership, failed durable receipt, activation refusal/channel loss,
and interruption after transfer, durable commit and activation. These are injected
boundary failures, not physical power-loss tests. Malformed inherited descriptors,
continuous lease exclusion, repeated updates and packaged callback behavior still
need independent acceptance. Repeated-update regressions now reuse the original
independent real-process probes: completed checkpoints, intent and commit state
are retained in exclusive `native-history-OLD-NEXT` directories, and only a new
successfully reserved transaction resets rollback/readiness/checkpoint state.
Journal cleanup opens the parent before unlink and syncs a hard-linked
`maintenance-intent.cleanup-pending` blocker before removing intent. Both native
and Python ordinary startup reject either blocker in both native HOME and runtime
home, even when those roots differ. Authenticated replacement authority admits
only its own validated JSON intent, never a cleanup-pending blocker. The guard's final unlink is
last (no fallible operation follows); a crash may conservatively resurrect it
and require recovery, rather than permit startup after a reported cleanup error.
This is not physical power-loss acceptance. PR391's early-Quit fix is included by ancestry.
A disposable source-level integration run is not a packaged installed
application, release, or approval to resume agents.

## Offline recovery staging boundary

The isolated PR401/PR378 integration keeps construction-scoped restored receipt
authority distinct from authenticated signed-update intent. Both require the
canonical retained lease; restored construction also refuses dual-root maintenance
markers and preserves its staging blockers and receipt identity. See
[design 034](design_logs/034-restored-universal-intent-integration.md). This is not
full activation acceptance.

The existing pre-settings recovery startup gate also consumes native maintenance
intent for every supported Python server starter. It checks both the native user
home and selected runtime home; inherited owned-channel identity never bypasses
unresolved crash state. See [maintenance intent](native-maintenance-journal.md).
This is a crash blocker, not a universal ownership lease or activation authority.

Settings restricted-review controls now serialize explicit Open/Close/Reopen operations.
A successful close clears displayed inventory; close failures retain the owned-review
presentation and a retry control. Consent is bound to the selected prepared-home path.
The read-only production wrapper is enabled based on independent exact-head native
IPC/preservation evidence; restore activation and agent resume remain unavailable.
Component tests alone do not constitute packaged acceptance.
Native-session reconciliation after Settings remount remains a separate gate.
On macOS, the app replaces the predefined Cocoa Quit item with a custom Cmd-Q
menu action routed through Tauri ExitRequested. The predefined item invokes
NSApplication terminate: directly and bypasses the awaited owned-backend handshake.
See `evidence/restore-webview-controls/REPORT.md` and the ordinary packaged Quit
continuation evidence for native acceptance (separate from adapter unit tests).

`backup.staging` provides library-only complete artifact inspection, SHA-bound
path approval, and private never-existing-home publication under a trusted offline
parent. It preserves the original DB and full working copy plus mapping audit.
Parent reservations and incomplete markers gate startup before settings; the
persistent review marker precedes working DB publication. There is no activation,
resume, runtime reset or existing-home restore. See [decision 029](design_logs/029-recovery-review-home.md).

## Backend ownership prerequisite

Server factories acquire a local POSIX home lease before settings/migrations and
release after orderly lifespan resource closure. Normal databases must resolve
directly in that canonical home (custom filenames/absolute paths are supported;
nested and external DB paths are rejected before runtime construction). This
one-directory/one-home invariant prevents overlapping homes from admitting the
same DB, including an ancestor writer targeting a descendant review database.
Generation/instance-aware
`/api/readiness` is separate from generic health and recovery marker identity.
This bounded slice does not enable maintenance mutation, updater or restore.
See [decision 032](design_logs/032-backend-home-ownership.md) for trust assumptions,
path-scoped identity and outstanding production acceptance gates.

## Native maintenance boundary

Ordinary Quit now has a resource-only contract separate from maintenance;
see [decision 056](design_logs/056-ordinary-quit-release-scope.md). It refuses
existing recovery markers, obtains and retains the validated private-channel identity
on cold startup without fencing admission, and asks
for an explicit leave-work-running choice for any session/helper inventory.
Default/cancel keeps ATC open without fencing or altering history. Affirmative
consent closes ATC monitoring and terminal connections while leaving provider
processes alone; persistence/reconnection are not guaranteed and no stopped
status is invented. Admitted work must finish before shutdown. Memory synthesis
and backup creation hold the shared admission gate for their whole operation.
Only successful original resource finalizers and DB/lease closure produce the
ordinary completion byte, followed by native exact-child natural wait. Pending
waits can retry. Finalizer failure/cancellation cannot authorize exit. Quit writes
no intent/checkpoint and obtains no new lease-transfer or mutation authority.
Internal maintenance cleanup retains the original strict intent/checkpoint/
lease-transfer path. WebSocket setup and each frame re-enter admission; an idle
socket is not active work, and fenced input is refused.

The user explicitly excluded automatic populated lost-custody recovery from this
release's required success gate. It remains disabled, with refusal/data/blocker
preservation tests and clear limitation disclosure required. Supported installed
restore/update/rollback/Quit/cold restart and the **original expanded-terminal UI
acceptance** remain mandatory. Existing Accessibility and installed acceptance
limitations are unresolved; this decision is not release acceptance.

The restart follow-up adds an awaited `ExitRequested` path (empty retained-runtime
inventory only) and a generation-bound non-reaping runtime-death observer with a
durable recovery blocker. It does not yet implement selected normal replacement,
candidate-to-desktop transfer, or automatic runtime-death rollback. The signed
installation gate remains disabled. See `evidence/feedback-updater-restart.md`.

The draft updater-supervisor follow-up shares exact-child custody between the
native adapter and desktop generation ledger. Maintenance shutdown requires
natural successful child exit and group absence while retaining the canonical
home/DB lease. Restricted paused restore review is explicitly not a normal
signed-update restart; normal-update finish remains refused until that replacement
handoff exists. This does not establish graceful normal Quit or packaged lifecycle
acceptance. See `evidence/feedback-updater-supervisor.md`.

Signed updater preparation now retains the exact Tauri Update object and verified
bytes in native custody, with epoch-based discard and a source-gated final lifecycle
install seam. No installation or shell restart is enabled; see the
[bounded updater activation report](../evidence/feedback-updater-activation.md)
for precise acceptance gaps.

Candidate startup has a single capped 30-second identity-handshake budget for
one-file frozen extraction/import (measured cold handshake: 7.93 seconds).
Generation, exact readiness identity, capability validation and short stop/HTTP
transaction deadlines are unchanged. The frozen controller close/reopen test
passes; this is not real-webview IPC acceptance or recovery UI enablement.

PR385 staged-review corrections stream receipt verification and retain a duplicated
canonical destination lease until exact-child reaping and group absence. Uncertain
Drop deliberately retains the descriptor for application lifetime; this is not
crash reconciliation. See [correction evidence and packaged gate](../evidence/feedback385-fix.md).

Draft bundle graph preservation now supplements the regular-file recovery path;
see [bundle checkpoint evidence and acceptance gaps](../evidence/feedback-bundle-checkpoint.md).
It supports internal versioned-framework links and staged atomic bundle exchange,
but does not yet authorize updater enablement or replace the confirmed preflight gate.

Restricted retained-owner finish and verified stopped-candidate single-file
rollback are described in [decision 039](design_logs/039-restricted-transaction-finish.md).
They retain recovery blockers and do not enable normal-runtime resume or crash replay.

The desktop's `OwnedBackend<CommandChild>` tracks only its own spawned sidecar
with monotonic owner-local generations; stale process events cannot clear a newer
handle or overwrite its startup error. The shared native maintenance transaction
orders admission fence/drain, owned shutdown, exclusive home lease, checkpoint,
mutation and paused generation-bound restart/readiness, with guarded rollback.
The production adapter now connects owned-channel fence/drain to authoritative
normal-runtime admission; see [bounded integration](native-maintenance-integration.md).
Startup exceptions/cancellation (including owned-channel creation failure) fence
and retain the exact process admission owner. Channel stop or resource teardown
failure also retains ownership; only successful channel/resource closure releases
it. Channel cancellation is awaited before resources close.
The native stop path now checkpoints the database, requests managed shutdown,
awaits resource closure, and receives/retains the same canonical flock descriptor
via SCM_RIGHTS. Ancillary parsing bounds every header and descriptor against the
actual returned control storage before adoption, retaining the installed prefix
on truncation/refusal. Bounded poll/receive also accepts queued valid handoffs
after sender exit without socket timeout reconfiguration.
Only an empty retained-session inventory is supported. Under that
retained lease, explicitly bound single-file sidecar/config sources can now be
durably preserved without clobber; restore checkpoint metadata remains review-only
and nonactivating. This is not a complete bundle checkpoint or persistent recovery
review marker. The dependent paused-candidate slice now starts the existing
restricted review app lifespan in a real private child inheriting the retained
canonical lease, persists its review marker before spawn and verifies exact private
generation-bound readiness; orderly stop requires reaped exit/group absence.
The worker now serves restricted HTTP on an exact native-bound inherited loopback
listener, with packaged entry dispatch and a confirmed preflight-only lifecycle
command. See [decision 040](design_logs/040-packaged-review-http.md) for the remaining
packaged execution and staged-home invocation gates.
Rollback and durable finish still refuse; signed installation/live restore remain
disabled. See [paused candidate boundary](design_logs/038-paused-review-candidate.md) and
[operational handoff](design_logs/036-operational-lease-transfer.md),
[payload checkpoint continuation](design_logs/037-native-payload-checkpoint.md)
and [database checkpoint decision](design_logs/034-native-database-checkpoint.md).
The same admission owner now requests fresh exact-identity provider quiescence
through `runtime.quiescence` during drain. One capped snapshot (LIMIT 257,
overflow refuses idle) includes status and exact identity; a 250 ms absolute
cooperative deadline covers inventory, cursor cleanup and all provider calls.
Inventory execution/fetch reserves the last 50 ms for cursor cleanup. This does
not forcibly terminate blocking or cancellation-suppressing implementations.
Evidence must match a fresh per-drain nonce, instance and generation, contain
valid typed identities and enum state, and carry monotonic observation/expiry
bounds inside the request lifetime. Every observation must remain unexpired at
the final decision; cached observations cannot authorize a later drain. Providers
are trusted to actually observe anew and exclude independent input until expiry,
not merely stamp fresh metadata on a cached result. Retained rows, including
terminal/error rows without a pane, remain unknown without authoritative evidence.
Active DB/admitted work blocks drain. Providers may implement read-only
`inspect_quiescence(identity, request)`;
existing terminal providers do not yet prove independent-input exclusion and
therefore remain unknown, never automatically interrupted or resumed. A successful
mock contract is not live provider quiescence or whole-process/DB exit.
The existing empty-only shutdown checks both `sessions` and
`provider_helper_runs` in one SQLite snapshot before duplicating the handoff
socket. Any row, including terminal history or an orphaned helper, refuses;
missing inventory tables refuse too. Empty inventories still use the existing
awaited finalizers and canonical lease transfer. This is an inventory prerequisite,
not populated cleanup evidence: no provider closure receipt or accepting populated
recovery path is supplied by this guard.
Ordinary Quit uses the separate resource-only path in decision 056. Populated
history prompts for explicit leave-work consent rather than permanently blocking
exit. This does not relax the maintenance inventory predicate or prove provider
closure. Current-schema helpers reference sessions with foreign keys enabled and
`ON DELETE CASCADE`; orphan helper inventory is still covered conservatively.
Installed ordinary Quit acceptance remains pending.
The maintenance lifecycle requires a write-once native intent record before
fencing; normal desktop startup refuses unresolved records before spawning.
This is not a DB checkpoint or universal admission/ownership authority. See
[native maintenance journal contract](native-maintenance-journal.md).
Generation tracking is neither a DB lease nor health/readiness proof. The native
owner also captures its spawned POSIX process group and provides a bounded,
exact-generation whole-group absence prerequisite; this does not prove escaped
processes/DB users exited and does not release ownership. See
[owned-group exit and DB-handoff prerequisites](native-owned-group-exit.md). Signed
installation and live restore remain disabled. Restored-home readiness must retain
persistent REVIEW MODE, never resume old agents. See
[decision 031](design_logs/031-native-maintenance-lifecycle.md).

## Backend Architecture

### Current release scope

The supported user workflow is Codex-only. Fresh runtime configuration and new
projects default to Codex. Settings and project creation do not expose provider
selection or Claude/OpenCode configuration. Provider abstractions, compatibility
APIs, and saved legacy identities remain intact for a future switching release.
Saved non-Codex defaults remain preserved; operators must stop sessions and migrate
configuration offline, not trigger live conversion. The entire Codex Runtime
Settings section (including its legacy warning) is now hidden, along with GitHub
integration UI, Leader health guidance, and Resource Limits controls. Backend
configuration, compatibility APIs, stored integration data, terminal lifecycle,
and token/usage telemetry remain unchanged. Central Context now requires explicit
project/session ownership and separates saved Tower memory from Global entries.
Read-only context-file endpoints expose only root AGENTS.md / CLAUDE.md in a
project's saved repository folder or a manifest-verified local session deployment.
Files are bounded to 64 KiB each; links, special files, binary text, arbitrary path
queries, recursive discovery and remote session reads are not supported. Global
context remains database-backed, not a shared filesystem folder. See
[settings/context simplification](design_logs/025-settings-context-simplification.md)
and [release scope and migration](design_logs/019-codex-only-release.md).
The Provider Helper Subagents settings section and its unused API/config controls
have been removed. Old `provider_helpers` YAML keys are ignored on load; they never
controlled runtime execution. Native Codex subagents, provider helper runtime/audit
contracts and storage, and token/usage telemetry are unchanged. See
[settings removal](design_logs/020-remove-helper-settings.md).

### Database backup and offline recovery

`.atcb` backups use SQLite's online backup API to preserve the complete database,
including committed WAL data, projects, and stored context. External repositories
and context-referenced files are not bundled. Archives are private, unencrypted
files; optional filtered YAML is reference-only. The live restore endpoint fails
closed with HTTP 409: replacing an open database and coordinating service restart
are not implemented. Service-level recovery validates strict archive members and
SQLite integrity, then publishes only to a new, unused offline database path,
never overwriting existing DBs or sidecars. Settings uses short Backup and Restore
descriptions, with coverage, security warnings, and technical recovery limitations
in collapsed optional details. Restore stays disabled with a concise accessible
safety explanation; backup creation and recent-history controls remain available.
Settings also provides a collapsed **Review a backup** selection: an absolute,
symlink-free trusted local `.atcb` path is inspected off the event loop through
`POST /api/backup/inspect`, using the existing exact-schema offline staging
inspector. The versioned response contains artifact hashes, project IDs/original
repository paths and a context count, not context contents or source settings.
It always denies staging and activation. Editing the selection invalidates the
visible review. This is inventory review only, not a staged home, path approval,
external-file availability check, or restored data. See
[decision 030](design_logs/030-settings-backup-inventory-review.md).
The separate **Prepare review-only restore** wizard now requires explicit
map/detach choices for every project, reviews a complete artifact-bound plan and
publishes only to a generated never-existing private review home. Thin worker-thread
`/api/backup/recovery/plan` and `/stage` adapters reuse the portable CLI/staging
engine and its durable reservation/review startup guards. They never replace the
active home or enable runtime. Both inventory surfaces validate responses at
runtime; staging failures are not retried automatically. See
[decision 031](design_logs/031-settings-review-home-preparation.md) for operation,
ownership, failure and acceptance boundaries.
See [backup safety and portability limits](design_logs/026-backup-safety.md)
before recovery. Slice 1 of the [staged cross-machine restore proposal](design_logs/027-portable-restore-proposal.md)
adds a library-only, versioned read-only archive coverage/schema report. Exact
schema/ledger support is fail-closed and never grants activation; external repo
and instruction references are explicitly NOT bundled or probed. Reference paths,
identifiers and exported reference metadata must be nonempty SQLite TEXT without
NUL; malformed fields raise a field-specific `ValueError`, even when reference
details are truncated. Manifest counts must be exact integers (not booleans or
floats); mismatches return a blocked JSON-safe report. Inspection never coerces
BLOB paths or changes archive bytes. Slice 2 adds a pure typed path-planning
contract with explicit map/detach decisions for every supplied project, chosen
local roots, collision rejection, and scoped/global typed context review. It has
no IO or apply capability, does not consume the capped inspection report as a
complete inventory, and always denies activation. Local availability validation
and activation remain separate gates. The later
artifact-bound new-home staging engine is exposed through the review-only wizard
above; live API/UI restore stays disabled.

### Application Layer (`src/atc/api/`)

FastAPI application with:
- **App factory** (`app.py`): `create_app()` with lifespan management
- **REST routers** (`routers/`): tower, projects, tasks, aces, orchestration, usage, settings
- **WebSocket hub** (`ws/`): channel-based pub/sub for real-time state

Packaged Tauri webviews call the loopback REST API cross-origin. The app factory
allows only `tauri://localhost` (macOS/Linux) and `http://tauri.localhost`
(Windows default), with explicit REST methods and the `Content-Type` header.
Credentials, wildcard origins, opaque `null` origins, and arbitrary web origins
are not enabled. Browser development uses Vite's same-origin proxy instead.
CORS governs browser response access, not authentication or WebSocket admission.
See [desktop API origin policy](design_logs/015-desktop-api-cors.md).

The desktop shell launches its owned backend explicitly in HOME, preserving
legacy HOME database/config paths regardless of Finder's cwd. It drains backend
output to `~/.atc/logs/desktop-backend.log`, exposes persisted launch/exit failures
to the startup gate, and stops its child on normal application exit. See
[desktop runtime policy](design_logs/016-desktop-backend-home.md).
Desktop packaging shares a native-only sidecar recipe between local builds and
CI, locks the coherent Tauri dependency graph, and bundles with PNG-derived icons
and the reviewed Developer ID identity before DMG creation. Release CI requires
all signing/notarization credentials, then gates uploads on signature identity,
hardened-runtime/entitlement checks, stapled app tickets and Gatekeeper assessment
on the app inside the actual read-only DMG (and on a separately retained app, if
present). DMG-only builds intentionally remove the intermediate standalone app;
the installer signature and its mounted contents are the release trust boundary.
After Tauri finishes packaging, the hook additionally submits the final signed
DMG to Apple, requires an explicit Accepted response, and staples its ticket.
Both DMG stapler validation and Gatekeeper open assessment with primary-signature
context must pass before mounting or upload; app acceptance cannot substitute for
container acceptance. See [rc29 container repair](design_logs/028-final-dmg-notarization.md).
Executable entitlement extraction explicitly requests XML from `codesign`; the
parsed dictionary must exactly match the reviewed library-validation entitlement.
Detach runs in `finally`, with a forced retry on failure; tool failures expose
operation/path/exit status and fixed safe reason labels, not raw output. See
[final-artifact verification](design_logs/025-final-dmg-trust-verification.md).
Hardened runtime
remains enabled; a bundle-scoped library-validation entitlement allows PyInstaller's
extracted ad-hoc Python libraries to load (applied to shell and sidecar by the
pinned bundler). No host security settings are changed. See
[packaging inputs and trust limits](design_logs/022-reproducible-desktop-packaging.md)
and [Developer ID release policy](design_logs/024-developer-id-release.md).

### Signed application updates

Settings and the update banner share a shell-owned release-discovery controller.
Desktop users can check public GitHub releases on demand without credentials;
SemVer/channel filtering is discovery, not signed-delivery acceptance. The native
updater is registered with check-only permission and the provisioned public key.
Release CI generates signed native payloads and a complete verified draft manifest;
explicit post-acceptance publication advances separate stable/prerelease HTTPS
feeds without SemVer regression. Download/install remains disabled until safe
active-work coordination and installed-native acceptance are complete. Release
CI binds native version and feed channel to validated SemVer tags, preserves Apple
trust gates and creates draft releases only. No release polling or automatic
restart occurs. Apple notarization alone does not enable updater trust. See the
[exact provisioning and acceptance contract](signed-updater.md).

### Domain Layer

### Orchestration Boundary (`src/atc/orchestration/`)

The new orchestration package is an internal normalization boundary that sits between ATC's product-specific internals and future external control surfaces like MCP.

Current responsibilities:
- normalize raw session types/statuses into orchestration roles and statuses
- expose session-oriented service methods (`get_session`, `list_sessions`, `spawn_leader`, `send_instruction`, `wait_for_session`)
- translate Tower/provider/runtime failures into a stable orchestration error vocabulary
- back the first orchestration REST routes under `/api/orchestration/*`

Design rule:
- Orchestration should wrap existing high-level flows where they already exist, not duplicate runtime behavior. For example, `spawn_leader` goes through Tower's submit-goal path, and `send_instruction` goes through the existing provider-owned delivery path.
- Runtime truth and recovery work must follow the provider-neutral plan in [`docs/runtime_truth_recovery_plan.md`](runtime_truth_recovery_plan.md): product layers depend on `runtime_state`, `delivery_state`, `blocker_reason`, and recovery recommendations, while provider-specific prompt detection/recovery mechanics remain inside provider adapters/classifiers.
- Managed agent handoffs use a shared provider-neutral lifecycle contract in `atc.orchestration.handoff`. Tower→Leader kickoff and Leader→Ace assignment must distinguish `session_created`, `startup_inspected`, `input_ready`, `payload_written`, `payload_submitted`, `child_reported_active`, `first_actionable_step_observed`, and `handoff_verified`; session rows, `202 Accepted`, `queued`, or `submitted` transport states are not execution proof.
- Leader kickoff hardening must follow [`docs/leader_kickoff_recovery_plan.md`](leader_kickoff_recovery_plan.md): Tower may treat a Leader as running only after provider-neutral kickoff evidence proves goal acceptance and actionable progress or task graph creation. Session existence, visible prompt text, `queued`, `submitted`, `sent`, or `202 Accepted` responses are not execution proof.

| Package | Responsibility |
|---|---|
| `tower/` | Tower controller loop, resource allocation, cross-project memory |
| `leader/` | Leader session lifecycle, context packages, task graph management |
| `core/` | Event bus, orchestrator, state manager, failure logger |
| `session/` | Session state machine, ace lifecycle, reconnect, SSH tunnels |
| `terminal/` | PTY streaming (tmux pipe-pane → FIFO → WS), output parser, monitor |
| `tracking/` | Provider-neutral token usage recorder, provider usage trackers, system resources (psutil), GitHub PR/CI |
| `rws/` | Remote Ace Server daemon for remote hosts |
| `agents/` | Shared agent deployment SOT — writes config files to /tmp |
| `providers/` | Provider-owned runtime adapters, provider-specific helpers, token collectors, and provider-native helper subagent mechanics |

### Data Layer (`src/atc/state/`)

- **SQLite** with WAL mode for concurrent reads
- **Connection factory** with retry logic
- **Dataclass models** (no ORM)
- **Append-only migrations** in `migrations/versions/`

## Frontend Architecture

React 19 + TypeScript + Vite application.

### Provider Tree

```
QueryClientProvider → AppProvider (WebSocket state) → Router
```

### Key Routes

| Route | Component | Description |
|---|---|---|
| `/dashboard` | Dashboard | Token usage charts, resource charts, project cards |
| `/projects/:id` | ProjectView | Leader console + ace terminals + task board |
| `/settings` | SettingsPage | Codex runtime, connection, GitHub, backup, and resource configuration; no helper controls |
| `/usage` | UsagePage | Full analytics charts |

### Layout (Option A)

- **TowerBar**: always-visible top bar with status, token usage, notifications
- **Left Panel**: project list + ace list
- **Right Panel**: Leader console with GitHub; task and context panels remain on the project page
- **Bottom Panel**: ace terminal tabs with keep-alive off-screen pattern

## Real-Time Communication

Terminal history uses full retained tmux backfill, provider-owned Codex inline
mode, and bounded cursor replay across reconnects. See
[terminal retention and limitations](design_logs/017-terminal-history.md).

Single WebSocket endpoint at `/ws` with channel-based pub/sub.

### Channels

| Channel | Payload |
|---|---|
| `state` | Full state snapshot + delta events |
| `tower` | Tower status, goal updates |
| `manager:{project_id}` | Leader status, task graph updates |
| `usage` | AI token usage events |
| `resources` | CPU/RAM/disk samples |
| `github:{project_id}` | PR status, CI results |
| `terminal:{session_id}` | Binary PTY frames |
| `logs` | Failure log entries |

## Database Schema

Core tables: `projects`, `leaders`, `sessions`, `tasks`, `project_budgets`,
`usage_events`, `provider_helper_runs`, `provider_helper_events`, `github_prs`,
`notifications`, `config`, `tower_memory`, `failure_logs`.

See `src/atc/state/migrations/versions/` for the canonical schema.

`project_budgets` is legacy inert storage retained for database and backup
compatibility. No limits/statuses are enforced or exposed in the UI/API. Historical
notifications and usage data are preserved; migrations are unchanged. Token
tracking, session counters, usage aggregation, `/api/usage/*`, and the `/usage`
page remain active. Provider context/output token limits are unrelated and remain.

## Startup Sequence

The internal restored transaction can explicitly commit a paused source rollback
at its exact reserved fresh generation into the existing desktop ownership ledger,
durably bind the commit to the checkpoint/transaction/runtime identity, and only
then privately unfence admission without resuming agents. Checkpoint/history and
destination custody survive; uncertain handoff remains recovery-required. This is
not destination activation or an ordinary Settings restore flow. See
[source rollback commit](design_logs/036-restored-source-rollback-commit.md).

The integrated ownership/maintenance composition binds the existing admission
and private owned-child channel to the canonical home lease's exact identity and
generation. Readiness is revoked before shutdown and the lease remains held until
resource closure. Normal/review HomeLease startup refuses unresolved native intent
before configuration. This does not authorize checkpoint, paused restart or
activation; see [operational integration decision](design_logs/033-operational-ownership-integration.md).

Before normal settings or startup, a persistent review-home marker selects a
separate restricted read-only app. Malformed markers and non-exact database schemas
fail closed; no normal runtime routers, WebSockets, migrations, cleanup or agents
are started. See [recovery review-home contract](design_logs/029-recovery-review-home.md).
This is a new-home recovery foundation, not an enabled restore/activation workflow.

Normal startup (without a review marker):

1. Run DB migrations
2. Start event bus
3. Start state manager
4. Start PtyStreamPool
5. Start Tower controller
6. Start resource monitor
7. Start GitHub tracker
8. Start provider usage sync services such as Codex JSONL token sync when enabled
9. Reconnect active sessions from last shutdown

Shutdown runs in reverse order, draining queues before closing DB.

The normal app lifespan also retains new Codex tmux creation provenance across
transient runtime services. The provider captures its tuple in the creation
response and revalidates it when inspecting the original handle. Session-record
inspection (including Ace's later `verify_alive`) can resolve an already retained
original through the provider-neutral creation boundary when its target is
unchanged in the current home/backend lifetime. Reconstructed handles themselves
remain unowned; unknown/reconnected sessions cannot register from DB equality.
Scope exit invalidates this provenance
without asserting resource closure; populated shutdown and recovery remain
disabled. Direct Codex start/input paths use the existing admission fence. See
[creation provenance limits](design_logs/055-runtime-creation-provenance.md).

Desktop log-drain I/O failures are reported through the existing startup/runtime
error state under the exact generation guard; pipe readers never receive Child
wait/reap authority. Unexpected backend death uses the non-reaping observer and
retains a durable recovery blocker. Normal update replacement shell/backend startup
and candidate transfer into the desktop ledger remain unimplemented; the restricted
review worker is not accepted as a successful normal restart.

Main-window CloseRequested synchronously prevents webview destruction until
ordinary Quit is approved, then requests the same ExitRequested path as menu
Quit and Cmd-Q. Pending consent and busy attempts retain the live UI across
repeated red-close/Cmd-W requests; refusal keeps retry available. Auxiliary
windows retain normal close behavior. Installed native gesture acceptance remains
required; routing tests and desktop compilation are synthetic evidence only.

### Owned monitoring after paused startup

A paused or replacement-pending lifespan constructs services without scheduling
consumers. A successful explicit Tower Start transitions the application-owned
monitoring group (heartbeat when enabled, resource/token/GitHub tracking and
configured automatic backups). The transition is serialized and idempotent;
failed provider creation never enables it. It does not clear durable pause,
resume historical agents, or rerun startup cleanup/reconnect. The lifespan owns
shutdown, including partially started services, and closes the transition before
teardown so a late Start cannot recreate tasks.

The private replacement activation path validates the retained native commit
before this transition and clears admission only after service startup succeeds.
An unpaused signed update or rollback additionally starts configured Codex usage
sync and memory cron, as ordinary startup does. Paused work consent and restored
source rollback do not authorize historical usage scanning or startup memory
consolidation (decision 054). Neither transition auto-starts Tower.

Restored destination settings retain current trusted routing-home policy through
an explicit source binding (see [Feedback407 policy fix](../feedback407-local-policy-fix-report.md)).
The private factory requires its revalidated retained source capability; cold
selected startup requires matching completed selections in both roots. Only the
named local provider/service sections of current source YAML are read, with
local overrides. The database and desktop endpoint remain destination-owned.
Destination YAML, archived config references, checkpoint config and SQL config
are never executable settings inputs. Invalid or unavailable source bindings
refuse before runtime construction; no ancestor discovery or permissive fallback
is allowed. Application-lifetime settings govern later explicit Start as usual.
Fresh recovery retains its separate configuration path.

Ordinary native restored activation supports one restore from an original local
home. A subsequent restore from a selected/generated home remains unsupported
(the existing native chained-selection limit); it needs a separate routing design.
Eligibility uses the existing bound journal home and checkpoint-config parent
before materialization, fencing, source stop and checkpoint, including the direct
materialization entry. Factory eligibility remains a second check. No ancestor
lookup or archived configuration execution is allowed. The selected destination
still depends on the retained original root, matching completion records and its
current optional YAML for executable provider/service policy. Missing optional
YAML uses defaults; invalid authority/config refuses. Native checkpoint ownership
of destination/config.yaml does not make it a settings source. Later cold startup
reads current original-source policy; the preflight does not freeze mutable YAML.
See [decision 058](design_logs/058-restored-trusted-local-policy.md).
