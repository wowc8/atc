# Settings: artifact-bound review-home preparation

Settings → Backup → **Prepare review-only restore** now connects the existing
portable recovery engine (PR #365) to a bounded map/detach wizard. This is usable
new-home staging, **not activation or replacement of the current installation**.
The exact short Backup and Restore descriptions and disabled live Restore remain.

## Operator flow

1. Enter an absolute, symlink-free trusted local `.atcb` file path. This is a text
   path field, not a native file picker. Inspection requires the exact supported
   schema and complete artifact inventory; no capped report becomes an approval.
2. Explicitly map or detach every project, including projects without a saved
   repository. For mapped projects, enter an absolute destination and chosen local
   root (one per line). Existing collision, ownership and confinement rules apply.
   The wizard does not expose generic root mappings; unresolved references remain
   unavailable. No repository or external context file is copied or checked.
3. Review project choices, roots, context path statuses and the generated new-home
   destination. Inputs freeze after planning. Check the explicit approval before
   **Create review home**. Close and reopen to discard a plan and choose again.
4. Successful preparation reports the home, new recovery generation and verified
   project count. It does not switch `ATC_HOME`, stop agents, start restored
   sessions or activate the home. For offline review on an unused port:

   ```sh
   python -m atc.backup.portable review --home /absolute/reported/home --port 8498
   ```

   Run from the installed/source environment that owns the recovery CLI. Never use
   desktop port 8420, remove safety markers, or point a normal app at a live source
   database. The restricted review app is read-only across restarts.

## Transport and safety boundary

`POST /api/backup/recovery/plan` accepts an operation UUID, inspected archive SHA,
project decisions and roots. It reuses `approval_document` and returns a minimal
projection of the complete SHA-bound approval (not stored context values or
configuration). The destination is generated under
`$HOME/.atc-restore-homes/review-<operation UUID>`; arbitrary destination paths
are not accepted. Planning does not create that directory.

`POST /api/backup/recovery/stage` requires explicit confirmation and the unchanged
projected plan/destination. It re-inspects the archive and recomputes the full
approval before calling `restore_approved`; the existing engine checks again
before publication. Source database, archive, current configuration and runtime
remain untouched. The parent must be a canonical owned mode-0700 directory, with
an owned private nonsymlink single-link lock; nonblocking advisory ownership
serializes cooperating Settings publications. PR #365's exclusive reservations,
incomplete startup blockers, private no-clobber publication and durable review
marker remain authoritative. Never-existing destinations only; no adoption,
resume, marker removal, migration, source configuration apply or activation.

Inspection, planning and staging run on worker threads, not the event loop.
Failures do not write event logs to the live database. Browser retries are disabled;
an uncertain staging failure disables further publication for that attempt and
shows the exact destination for offline inspection. Closing Settings cannot cancel
an in-flight worker or undo a published home; inspect that destination before
starting over. Completed homes remain review-only until explicitly handled offline.

This is a trusted same-user/local-filesystem interface, not authentication or an
adversarial-filesystem protocol. Archive hashes establish content consistency,
not publisher authenticity. The 2 GiB input limit is not an encryption guarantee
or a general disk quota. Ancestors and archive ownership must remain trusted;
other CLI/external writers are outside the advisory Settings lock.

## Response validation and acceptance

The shared inspection validator also hardens PR #366's inventory surface: version,
state, both hashes, safe nonnegative integer counts, unique project IDs, nullable
text paths and denied staging/activation are checked before rendering. The wizard
checks exact artifact/request binding, every projected project/context row and
inventory counts before approval, then verifies destination, paused review mode,
canonical fresh identity UUIDs and project count before showing success. Backend
recomputation, not browser validation, is the publication authority.

Focused tests exercise real synthetic archives, no-write planning, stale/tampered
approval rejection, ownership/lock/symlink/existing-target failures, confirmation,
restart review isolation, runtime denial and source preservation. Frontend tests
cover explicit choices, frozen approvals, malformed responses, ambiguous failure
without retries and reset. `portable-recovery.yml` executes inspection endpoint
and wizard endpoint tests (not merely filename triggers), plus the focused React
contracts and frontend build.

Browser acceptance is reproducible with `scripts/restore_wizard_fixture.py`
(explicit worktree `PYTHONPATH`, asserted provenance, disposable HOME/ATC_HOME,
nonproduction port), Vite, and `frontend/scripts/restore-staging-smoke.mjs` using
`ATC_EVIDENCE_DIR`. Actual Settings uses real inspect/plan/stage endpoints; unrelated
REST/WebSockets are mocked. Reports capture page/console/network failures,
screenshots, the published identity and exact Settings writes. Fixture shutdown
records source/archive hashes and runtime-launch guard calls. This is source/browser
acceptance, not packaged-native acceptance or a complete portable restore release.
Stop the fixture with SIGINT (Ctrl-C) so Uvicorn returns through its outer evidence
and temporary-home finalizers; verify `fixture-final.json`, source preservation,
home removal and closed listener ports independently. A SIGTERM replay in Uvicorn
can exit before the outer finalizer; do not infer cleanup from port closure alone.
