# 047 — Candidate-bound signed-updater confirmation caller

The native signed updater already retains the verified Update/bytes pair and
registers a lifecycle-backed confirmed install command. The shared frontend
controller previously discarded candidate_id/install_enabled and its install
method was a no-op. Connect that caller, without opening native acceptance.

- Require desktop native availability AND a verified, install-enabled candidate
  with a positive JS-safe integer identity. Public GitHub metadata is not trust.
- Explicit ConfirmPopover authorizes only the prepared candidate captured by that
  render. Key confirmation surfaces by candidate identity, and refuse stale
  callbacks using exact retained object identity. Settings can install a native
  candidate without unrelated GitHub discovery; banner version must match.
- Consume frontend custody and acquire a synchronous single-flight lock before
  awaiting IPC. Prepare/discard cannot race committing; download cancellation
  remains available before commit. Never auto-retry install or claim no mutation
  after an uncertain response. Native remains final authority over all lifecycle
  decisions, leases, checkpoints, generations and paused readiness.
- Do not call plugin install/relaunch or promise app-shell restart. Native
  availability=false and SIGNED_FIXTURE_ACCEPTED=false stay unchanged until actual
  signed installed-app acceptance and independent review authorize enablement.

Hook and real Settings component tests mock only native transport; they do not
establish registered IPC, signature validity or installed updater acceptance.
