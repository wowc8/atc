# 038 — Actual inherited-lease paused review candidate (dependent on PR380)

Base: PR380 `ba23302d9eb83364b500d0090723251219038867`; isolated author branch `sol/paused-candidate`. This is a dependent draft, not approval of PR380 and not enabled installation.

## Implemented

`NativeAdapter::bind_candidate_command` accepts a trusted absolute native-only worker command, never IPC input. `start_paused` requires the validated retained canonical descriptor, exact next owner generation, original backend instance identity and journal home. It exclusively creates private `.atc-review.json`, syncs file and home directory **before spawn**. Existing/corrupt markers refuse without overwrite. The original unresolved maintenance intent remains present.

`Candidate::start` uses a private inherited socketpair and the retained canonical flock descriptor. Only child-side pre_exec clears CLOEXEC, and a separate child process group is created; the parent descriptor is neither unlocked nor reopened. The child verifies canonical lock device/inode/regular/single-link identity. It binds the native generation to persistent review UUID and checks marker identity before and after startup. `paused_candidate::serve` starts the existing restricted review app lifespan, including immutable exact-schema DB inspection; no settings, migrations, normal routers, reconnection, providers or runtime services are constructed. The child has no TCP listener: this slice proves private readiness of the actual restricted app startup, not desktop HTTP/UI availability.

`NativeAdapter::readiness` requires the candidate generation and retained lease, bounds private receive by one absolute deadline and compares the whole response exactly (protocol, native generation, persistent review identity, ready/fenced/paused/review flags), then rechecks/reaps the exact owned direct child before affirmative readiness; inherited descendant sockets cannot substitute for it. No public health can authorize it. `stop_candidate` uses one absolute two-second transaction deadline for send, acknowledgement and reaping; it sends private stop, requires post-lifespan acknowledgement, successful reaped process exit and whole process-group absence. Markers and parent lease remain held. Wrong generations cannot consume the handshake or stop the candidate.

## Fail-closed / limitations

Normal HomeLease/CLI startup still refuses unresolved intent, including after child/controller crash and descriptor closure; this slice does not remove/adopt that guard. Marker creation/spawn/readiness/stop failures do not delete durable blockers or resume anything. The worker is deliberately a restricted review process, **not a packaged selected-sidecar launcher or running HTTP server**. Command binding is trusted controller-only and not wired into user installation.

Rollback and durable finish remain explicit refusals. Failed/crashed candidate stop reconciliation, full bundle checkpoint, selected executable/package trust verification, rollback generation restart (current adapter accepts next generation only), durable ownership transfer, HTTP serving and installed-native acceptance remain future work. Single-file PR380 preservation does not cover an application bundle. No production restart, agents, keys, signing, merge or release.

## Validation

Real production Rust adapter -> disposable managed Python backend -> SCM_RIGHTS retained lease -> actual review child -> exact private readiness -> orderly stop/group absence tested in native maintenance crate. Python real subprocess tests cover success, wrong native generation, corrupt marker and child kill; normal HomeLease refuses while retained and after descriptors close because unresolved intent persists. Existing review app tests retain zero-runtime guarantees. Focused results and publication identity are in external `evidence/feedback-paused-candidate.md`.
