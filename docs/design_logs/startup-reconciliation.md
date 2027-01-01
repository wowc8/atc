# Startup runtime-death reconciliation via explicit OS reboot evidence

## Decision

Continue the canonical lock-location fix without weakening ownership or treating
historical pre-admission `PermissionError` output as process-exit evidence. Add a
macOS-only explicit arm → actual reboot → reconcile operation. The exact narrow
protocol-1 runtime-death intent is retained until an OS-owned host identity and
changed boot-session UUID match a pre-reboot durable receipt. Hold a newly
exclusive canonical lease throughout both operations; preserve evidence and
publish durable no-auto-resume policy before second-blocker marker cleanup.
No database or runtime identities are repaired/adopted. Same-uid code remains
trusted, matching the existing private-channel trust boundary.

Native startup probes lock creation/exclusion before any child reservation so
future pre-admission lock failures do not enter runtime-death handling. This
probe is not admission and does not replace the backend's retained exclusive
lease. Existing historical markers are never automatically cleared.

Reuse `fresh-source-recovery.json` with a new fail-closed discriminator so the
previous released backend rejects an unfamiliar pause state rather than silently
ignoring a new filename. The arm and exact original marker archive remain after
success; interrupted publication has no automatic replay/retry.

## Validation and limits

See [operator runbook](../startup-reconciliation.md). Disposable injected-boot
unit/lifecycle tests are not actual reboot, installed GUI, signature or release
acceptance. Independent review and real macOS disposable reboot/packaged lifecycle
acceptance remain gates before a user build is released. General lost-custody,
restore/update recovery and publication failure recovery remain out of scope.
