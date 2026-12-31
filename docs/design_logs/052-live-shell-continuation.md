# 052 — Live installed-shell continuation (enablement still closed)

## Decision

Replace abort-only admission with a reserved live anonymous-channel startup path.
Explicit native signed-update confirmation remains the sole installation caller;
frontend readiness is not consent. Neither enablement guard changes.

The old shell retains the exact spawned installed-shell `OwnedChild`, channel and
canonical lease throughout reversible staging. It stops and reaps the warm backend
candidate before sending `start`. A sibling shell cannot inherit Rust `Child`
wait authority, so the new shell spawns its own backend and retains the child and
private transport before readiness. All inherited lease descriptors refer to the
same locked open description. No disk receipt grants startup/adoption authority.

The reserved entrypoint validates executable, embedded version, continuation,
canonical home and lease inode/device before entering Tauri. Malformed reserved
arguments never fall through to ordinary startup. The new shell bypasses ordinary
fresh-backend startup while update intent remains, carries forward the selected
public port and uses the installed sibling `atc-server` sidecar.

Readiness binds the complete continuation, backend instance, new backend identity,
native generation, paused/fenced state and mounted frontend acknowledgement.
`finish` records the commit boundary before sending the live commit. The receiver
rechecks its backend at commit, persists acceptance and acknowledges that it is
waiting for old-shell exit. Only then does the old shell approve its own exit.
A kernel lifetime watch (kqueue on macOS, pidfd on Linux), installed before staged
admission, must observe actual parent exit before new-shell ledger attachment and
backend activation. No PID polling, signaling or backend adoption is used.

Precommit abort acknowledges only after exact backend child/group cleanup; the
old shell also awaits installed-shell exit before rollback. Any commit/channel/
cleanup uncertainty retains custody and the durable intent, refusing rollback or
ordinary startup. The new runtime retains normal death observation and graceful
quit semantics. Agents remain paused; activation never resumes them.

## Validation boundary

Disposable tests exercise inherited FD dispatch/CLOEXEC, start/abort/disconnect,
version rejection and actual kernel exit watching. The version-rejection fixture
keeps the anonymous peer alive until receiver exit, so disconnect validation cannot
race the exact image/version error assertion; disconnect has its own explicit case.
Real Python backend fixtures
exercise the new runtime's lease, private-channel readiness, ledger attachment,
activation, abort cleanup and graceful quit. Their UI flag is supplied by the
fixture, not a real webview. Actual desktop lib/bin compile and frontend typecheck
are separate gates, not installed-product acceptance.

Still required before enablement: independent source review, exact-head hosted CI,
real signed disposable installed-app update with new GUI/version readiness and
old-shell exit, complete crash/timeout/I/O-failure matrix across both processes,
restore acceptance and released/installed runtime acceptance. The guards remain
false until those gates pass.
