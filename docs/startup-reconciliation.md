# Explicit reboot-gated startup reconciliation (macOS)

This is a narrow, operator-consented recovery path, not general crash recovery,
DB repair, runtime adoption, restore replay, or a release acceptance receipt.
The historical pre-ownership `PermissionError` is diagnostic context only. Neither
that log, a runtime-death marker, a PID scan nor an available lock proves that
previous processes exited. v0.1.5's lock-location correction does not resolve an
already retained marker.

## Admission and evidence

Only a protocol-1 `runtime_death` intent with phase `intent`, all three generations
exactly integer 1, checkpoint `unavailable` and `activation_allowed: false` is
supported. Extra fields, other intents, cleanup guards, transaction/selection/
review/staging state and prior recovery policy/archive refuse. Canonical,
uid-owned, non-group/other-writable home and `.atc` directories are required.
Do not chmod, move, replace, or remove records to force admission.

`arm` retains the original marker and exclusively publishes a receipt bound to
its exact bytes, canonical home path/device/inode, OS hardware UUID and current
OS boot-session UUID. It requires the canonical exclusive home lease. Arming is
not an exit assertion and does not authorize startup. The user must then reboot
the same Mac. `reconcile` queries OS identities itself and requires the same host,
a different boot-session UUID, the exact receipt binding, and a newly acquired
exclusive canonical lease held throughout publication. No CLI flag supplies boot
or host evidence. Same-uid code is trusted, as with existing native channels.
Administrative lock-namespace changes and active lock deletion remain unsupported.

## Operator sequence — only after review/build acceptance

These are instructions, not actions performed against the user's home by tests.
Use the newly built sidecar or its source entrypoint, as the home-owning user.
Quit the desktop normally where possible; do not enable automatic agent startup
or arrange an intervening launch. Preserve the home and records for diagnosis.

```sh
# Source equivalent; installed sidecar uses --startup-reconciliation before action.
python -m atc.core.startup_reconciliation arm \
  --home /Users/Madison --confirm-reboot-recovery
# Reboot this Mac through the OS; do not merely restart ATC or log out.
python -m atc.core.startup_reconciliation reconcile \
  --home /Users/Madison --confirm-reboot-recovery
```

Both the `atc-server --startup-reconciliation ...` console entrypoint and frozen
`atc-server` sidecar dispatch before normal settings/services/database startup.
A previous reboot without this implementation's arm receipt is insufficient.
Any busy lease, uncertain evidence or publication error means **stop and retain
all records**. There is no automatic retry, re-arm, cleanup or bypass; partial
publication requires separately reviewed recovery. Do not delete markers or arm
receipts manually.

Success archives the exact original intent in
`.atc/startup-reconciliation-original-intent.json`, writes and syncs the durable
`fresh-source-recovery.json` policy with state `startup_reconciled_paused`, then
cleans the marker using the existing second-blocker cleanup protocol. Arm and
archive remain evidence, not process custody. The policy is published before
marker removal; errors retain the marker or cleanup guard. A crash may leave a
conservative blocker requiring review. No database, config, session row or provider
state is rewritten. A subsequent ordinary launch must still acquire its own
lease; normal lifespan startup remains paused, including reconnect, Tower auto
start and background agent services. Explicit manual actions are not authorized
by this command and the durable pause is not automatically cleared. v0.1.5 rejects
the unfamiliar existing policy state instead of silently auto-resuming agents.

## Prevention and remaining gates

Desktop startup now probes the canonical lock before creating a backend child or
reservation. A pre-admission lock failure is a startup error, not a runtime death.
The probe drops its lease and is never backend admission or process-exit evidence;
the backend must independently acquire and retain exclusive ownership. Historical
markers still block ordinary launch until the explicit recovery above succeeds.

Disposable tests exercise injected boot change, actual factory/lifespan/SQLite,
paused readiness, orderly backend Quit and cold construction. These do not prove
an actual reboot, installed sidecar behavior, signed packaging or GUI Quit. Before
a user build/release: independent safety review, CI, signed packaged sidecar/native
build, disposable real macOS arm/reboot/reconcile and paused launch/readiness/Quit/
cold-restart acceptance are still required. No release/merge or production recovery
is authorized by unit tests or this runbook.
