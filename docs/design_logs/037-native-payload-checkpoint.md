# 037 — Native single-file payload/config checkpoint continuation

The native adapter can now bind trusted absolute sidecar/config paths (no IPC
surface) and save both under `.atc/native-checkpoint` only after validating the
SCM_RIGHTS-retained canonical home lease. Exclusive private directory creation,
no-follow regular single-link source opens, exclusive destination creation, file
syncs, completion metadata and directory/parent syncs preserve old bytes before
mutation. Source size/mtime changes refuse. Source executable permissions are
retained without special bits. Existing/partial directories refuse overwrite and
remain recovery evidence. Restore checkpoint metadata says `mode=review` and
`activation_allowed=false`; this metadata is NOT the recovery home's persistent
review marker and is not candidate-startup authority.

Scope is explicitly one sidecar file plus one config file, alongside the existing
backend-created database checkpoint. It is NOT a recursive signed desktop bundle
checkpoint, a complete recovery manifest tying all three artifacts together, a
rollback implementation or permission to resume agents. Trusted callers must bind
the exact files their operation can mutate; this is not a general-purpose safe
arbitrary operation interface. Parent directories are trusted native paths.

Interrupted state resumed at f2ce8a57323029ac0361d9e4dfe9db64cd0d2ca3,
including PR379 repeated-cancellation correction e347ec44aa9de6c005c133ad1f0f7ee4ae8b8831.
The persisted Rust test originally failed compilation because its checkpoint
binding method did not exist. This implementation completes that test rather than
restarting the stop/SCM_RIGHTS audit. Concurrent channel creation exposed equal
clock timestamps in the same process; a process-local atomic sequence now avoids
same-stamp rendezvous collisions while preserving exclusive directory creation.

## Verification

- Full isolated production-module Rust suite, serialized: 40 passed.
- Real native -> managed Python child test now checkpoints payload/config after
  shutdown and receipt, verifies old bytes, review/nonactivation metadata,
  no-clobber and unresolved intent; competing HomeLease still fails with
  BlockingIOError after checkpoint. Existing DB checkpoint contents preserved.
- Three isolated filesystem tests cover symlink refusal/retained partial blocker,
  missing config/no completion, executable permissions and preservation after
  mutating source files.
- Exact worktree Python focused suite including repeated cancellation: 117 passed,
  one Starlette deprecation warning.
- Earlier parallel Rust runs: first encountered rendezvous timestamp collision
  and stale refusal assertion, both fixed; later 39/40 with pre-existing
  process-group observation race. Final serial 40/40 is not evidence that all
  parallel process observation races are fixed. No test skipped.

## Remaining boundary / next author

`start_paused`, `readiness`, `stop_candidate`, `rollback`, and `finish` still refuse.
No candidate process was implemented or launched in this continuation. Existing
`backup.review.create_review_app` acquires a new HomeLease and therefore cannot
be used directly beneath the retained native lease. A trusted, narrow inherited
same-open-description lease bootstrap must validate canonical identity and the
reserved candidate generation, construct the existing read-only review app for
restore, and use private owned readiness rather than public health. It must
persist/validate the actual recovery review marker before startup and must never
load normal settings/runtime or auto-resume. Signed-update paused runtime needs
its own actual fence/startup wiring. This is unfinished implementation, NOT an
architectural impossibility or a safe-disable substitute for the requested full
finish. Native install/restore invocation remains disabled pending that work,
rollback/handoff and full packaged desktop acceptance.

No main merge, release, production operations or signing/key access performed.
