# Sol restored-home activation implementation — 23:15 assignment

## Publication

Draft PR: https://github.com/wowc8/atc/pull/396 . Implementation commit
`7712a34` (follow-up evidence-only commit records publication and log whitespace).
No merge, release or hosted-CI conclusion. An initial staged whitespace check
flagged only an extra final blank line in the retained native log; removed in the
publication follow-up, with final full branch diff check required below.

## Result: committed implementation slice; full activation INCOMPLETE / draft only

Author: Sol (`gpt-6.1-sol`). Isolated worktree:
`/Users/mcole_studio/AI_Stack/agents/stack_overflow/atc-restore-activation-2315-sol`,
branch `sol/restore-activation-2315`, freshly fetched base
`f5ae55fceb1afafb8a70bd930accd58254e26537`. No merge/release requested or performed.

## Ownership acquired, not another audit

Before source changes, read the four requested coordinating reports, current open
PRs, complete worktree list, process inventory and current relevant worktree status.
Fresh main fetch still equals f5ae55. `feedback-next-gate-2304.md` explicitly hands
normal restored-home activation to a newly assigned disjoint Sol implementation;
completed clean-main fixture is no longer active. No current normal-activation PR
or executing source author was present in the fresh observations. Open PRs were
371,372,378,386; none claims this normal-restore slice. Historical
`atc-normal-runtime-handoff` is d6de4d292ff5e56a70dc7e54af60f262bc93ac8f,
commit time 20:27:06Z, with untracked historical evidence only. Existing
`atc-signed-fixture-sol` is a9d8051 with foreign untracked historical fixtures,
not an active normal-restored-home source claim. Both remain untouched.
PR378's separate author/investigation was not edited, retested, merged or adopted.
Observed old orphan fixture processes remain their existing owners' obligations;
none was signalled or reused. This author owns only this new branch and its tests.

## Actual production integration implemented

- Existing Settings recovery router now has activation plan/prepare integration
  endpoints. Server derives the dedicated operation-bound staged home, not a
  caller-selected live overwrite path. No Settings UI enablement yet.
- New `backup/activation.py` validates the existing staging receipt against all
  staged file hashes and exact review identity under the existing canonical
  `HomeLease`. Consent binds archive, mapping approval, intended-root/project
  decisions, mapped/source DBs, destination, paused policy and no-auto-resume.
- Preparation revalidates the exact consent, acquires exclusive destination
  ownership, and durably publishes a transaction UUID/state/document with existing
  exclusive no-follow/fsync staging primitives. This is an actual persisted
  transition reservation, not only a refusal or static report.
- No source DB, mapped DB, config, mapping audit or existing review marker is
  modified. No provider/runtime is started and no agent resumes. Hashing databases
  streams rather than loading their full contents into memory.
- Python review/startup refuses any pending transition path, including interrupted
  bytes. Native ReviewSession refuses the same marker before AND after taking the
  destination lease, closing the check/flock race with preparation. No marker
  deletion, live overwrite, inherited-lease exemption or automatic repair added.

## Verification freshly executed

- Red before implementation: new seven-case suite failed because activation module
  did not exist; preserved here as development history, not a runtime defect.
- Final focused Python: **76 passed**, including eight new activation cases plus
  existing staging/durability/review/wizard coverage. Retained
  `evidence/restore-activation-2315/python.log`.
- Changed Python Ruff checks pass; `mypy --strict src/atc/backup/activation.py`
  passes; `git diff --check` passes.
- Actual production-module native review fixture: **1 passed,71 filtered**, locked
  standalone native-maintenance crate, independent target directory
  `/private/tmp/atc-restore-activation-2315-target`. It exercises review open,
  exclusive ownership, close/reopen, preservation, changed-artifact refusal and
  new pending-transition refusal. Retained `.../native.log`.
- First native execution failed `candidate_readiness_failed`: relative PYTHONPATH
  became invalid in disposable child cwd. Authorized retry used absolute isolated
  source path and passed twice; no timeout/assertion weakening or approval bypass.
- Initial guessed cron interpreter did not exist; infra interpreter lacked pytest;
  verified existing bare_metal_agent_env interpreter used thereafter. No package
  installation or global environment mutation. Existing FastAPI deprecation and
  native dead-code warnings are nonfatal.
- No matching new fixture process remains (`pgrep` no matches). Final scan found
  no `/private/tmp/activation-*` fixture directory. The isolated Cargo target is
  intentionally retained. No build/app/backend/agents were restarted in production.

## Exact remaining gates / do not merge as usable activation

1. Ordinary Settings intended-root/map/detach consent/cancel UI and supported
   native invocation. Current endpoints are draft backend integration only.
2. Native source admission fence/drain and continuous source+destination custody;
   authoritative all-writer/process-tree closure and complete durable checkpoints.
3. Separate normal candidate generation with persisted stopped/interrupted recovery
   state; disable every reconnect/spawn/scheduler/replay front door. Original
   staged snapshot must remain rollback material; never merely remove its marker.
4. Exact transaction/instance/generation private readiness, normal routers/runtime
   with agents paused, and atomic selected-home/desktop ledger ownership handoff.
5. Persistent status/recovery and explicit abort/rollback. **This draft prepares
   and deliberately blocks; it cannot yet recover/activate the pending home.**
   Therefore do not expose a user-facing prepare button or merge as usable restore.
6. Failure-injection across publication/start/commit/restart, rollback, ordinary
   native Quit/restart/second Quit and descendant/listener/lease closure.
7. Independent parent review, combined PR378 reconciliation/CI, packaged and final
   downloaded cross-home acceptance. Existing updater/release owners stay separate.

Design log028 and Architecture link record these gates in the repository. No
shared completion ledger, old dirty worktree, key/secret, job, feed, release or
production resource was modified. Reusable absolute-PYTHONPATH fixture pitfall was
added to the already-loaded ATC skill reference. Publication identity is reported
with the draft PR; no green hosted CI or independent approval is claimed.
