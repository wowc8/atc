# Native maintenance integration (bounded source gate)

Normal app creation installs one process-wide admission gate before resource
startup. All RuntimeService instances, Tower background delivery, HTTP mutations
(including legacy cleanup GET), existing socket input and new sockets share it.
Task-owned nested work can finish after fencing; detached tasks must re-admit.
Open sockets conservatively count for their lifetime and can block drain.

Desktop startup provisions the existing private 0700 Unix rendezvous adapter and
passes its path plus native owner number only to its owned sidecar. Normal
lifespan connects after resources start and cancels/awaits the channel before
resource teardown. Backend UUID generation and native owner generation are bound
through identity/fence/status frames, not equated or discovered via trusted HTTP.
Same-UID processes are trusted. Windows refuses. No bearer/signing key is created.

This change reconciles and reuses Sol's existing native adapter (83a9acd) and
admission implementation (9f666bd), but does NOT import the unapproved home lease
implementation. PR369 and its worktree are untouched. `maintenance_lifecycle`
is the new integration seam; when ownership is integrated it must use this exact
gate rather than install another middleware/global owner. Instance identity is
canonical-home-derived, NOT a lease; generation is fresh per app construction.
Review homes return before normal integration and remain review-only.

The gate is sticky, errors retain it, and drain only labels empty inventory or
terminal rows without runtime identities idle. Retained panes are unknown.
An idle report never authorizes shutdown or mutation. All stop/lease/checkpoint/
paused-start/rollback adapter methods continue to refuse. No updater install,
activation IPC, restart, agent interruption or automatic resume is enabled.

## Validation and remaining delivery

Tests were written first and failed at the missing integration import. Local
Python green validation is currently approval-blocked by PYTHONPATH provenance;
CI executes the exact-source synthetic backend tests and disposable owned-channel
children on macOS. Standalone Rust tests exclude those two children locally.
Full desktop compilation/package startup is a separate unexecuted gate.

Required next: exact-head independent tests/review; reconcile PR369 universal
ownership with this gate; authoritative retained-runtime quiescence; bounded
whole-process-tree/DB exit and lease transfer; durable journal/checkpoint and
crash recovery; paused exact-generation startup/readiness; guarded rollback;
reviewed native confirmation/install integration; protected feed publication;
signed packaged upgrade/rollback and portable activation acceptance. PR370's
public key/candidate wiring is retained unchanged. This is NOT complete signed
update delivery or portable restore.
