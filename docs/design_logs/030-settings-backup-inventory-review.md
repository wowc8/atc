# Settings backup inventory review

## Decision

Provide a read-only selection/review bridge before adding mutation to Settings.
The offline CLI already supports artifact-bound path planning and publication to
new, permanently review-only homes. Those contracts do not constitute a live
activation coordinator. Settings must not call staging implicitly or present an
inventory as restored data.

`POST /api/backup/inspect` accepts only `{"path": "/absolute/file.atcb"}`.
The file must be regular, canonical/symlink-free, local and at most 2 GiB. The
existing `inspect_staging_archive` copies it into private temporary scratch and
validates exact schema, manifest, relational integrity and the complete inventory.
The synchronous inspector runs in a worker thread, not on the application loop.
No source YAML, external repository or context-referenced file is opened.

The response is version 1, state `inventory_review`: archive/database SHA-256,
project IDs and original repository paths, total context count, and literal-false
`staging_allowed`/`activation_allowed`. It omits context contents, settings,
historical runtime identities and the full serialized inventory. Hashes identify
the inspected copy, not the future contents of a selected path, and are not
approval, authentication or a persistent plan. Every later operation must inspect
again and use the existing artifact-bound approval contracts.

The UI lives in a collapsed **Review a backup** disclosure under Restore. It
accepts a typed local path (not a browser file upload or native file picker),
disables editing during inspection, clears results on edits, does not retry
implicitly, and explicitly says no data has been restored. The exact short Backup
and Restore descriptions and disabled Restore button remain unchanged.

## Safety and limits

This bridge inherits the local application's trusted same-user API/filesystem
boundary; it is not an untrusted upload service. Path validation is not hostile
filesystem race coordination. The existing inspector's scratch/resource policy
still applies; the 2 GiB source limit is not a total memory/CPU budget. Concurrent
inspections are not a durable job queue and must not be exposed as a public service.
Temporary extraction is expected; source archives, real homes and the live DB are
never written by this endpoint. Inspection failures do not write live event logs.

Remaining delivery gates: explicit complete map/detach review, chosen local roots,
artifact-bound approval, deliberate new-home offline publication/ownership UI,
restricted destination-home review, then a separately designed/independently
reviewed activation coordinator with active-work drain, exclusive DB ownership,
generation-aware readiness, restart and rollback. No stage/activate endpoint is
added here; `/backup/restore` continues returning 409. This is not complete restore,
installed-app acceptance, or a release.

## Validation

- `tests/unit/test_backup_inspection_api.py`: real synthetic `.atcb` through mounted
  backup router, redacted inventory, zero staging/runtime/config/migration calls,
  byte-preserved source/disposable home, invalid selections and extra-field denial.
- `RestoreInventory.test.tsx`: selection, pending/error state, edit invalidation,
  exact inspection request and incompatible-server fail-closed behavior.
- Existing `BackupPanel.test.tsx`: exact short copy, optional warnings, disabled
  restore/no action, creation/status/list regressions.
- `frontend/scripts/restore-inventory-smoke.mjs`: actual React app/Settings in
  Chromium with explicitly mocked REST/WebSocket; Dashboard baseline, collapsed
  and reviewed screenshots, only the inspect request, error instrumentation.
  Run against isolated Vite (`--host 127.0.0.1 --port 5197 --strictPort`), then
  `node scripts/restore-inventory-smoke.mjs`. Outputs default to
  `/tmp/atc-restore-bridge-evidence/browser`, overridable with `ATC_EVIDENCE_DIR`.
  This is browser UI acceptance, not native or end-to-end offline staging proof.
