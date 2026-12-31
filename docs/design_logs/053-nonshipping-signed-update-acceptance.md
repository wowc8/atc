# 053 — Separate signed-update acceptance executable

The production updater cannot enable installation before actual signed installed
acceptance. The old generated harness rewrote that guard and HTTPS policy, copied
the same embedded version into both apps, and awaited an obsolete old-webview
completion. Replace it with an explicit nonshipping Cargo integration executable.

Extract the existing verified-candidate transaction and desktop builder/registered
handler/awaited Quit without changing their guards or verification. Shipping IPC
checks the original false gate before candidate consumption or any maintenance
mutation. The test executable includes those real sources and adds its own
commands only in the integration target. No feature, environment or webview flag
opens shipping installation. A single embedded-context constructor avoids duplicate
macOS plist symbols while preserving actual native version overrides.

Acceptance admission requires explicit consent, native-created private temporary
install/home roots and the controller's held reservation. Normal private backend
ownership, canonical lease transfer, install-root binding, signature re-verification,
code-signature/version/probe checks and the live continuation remain unchanged.
Test-only installed-probe rejection exercises the real post-install rollback path.
Actual frontend readiness is required; the driver does not inject its acknowledgement.

The controller now builds from a retained exact-commit Git archive instead of
accepting an arbitrary donor app or frontend dist. Tracked dirt and stale HEADs
refuse; untracked/ignored working artifacts are never copied. The existing sidecar
and frontend recipes run in the extracted source before both acceptance targets
are compiled with locked Cargo. Recorded invocations, sanitized environments,
tool/dependency identities, source archive/manifest, frontend, retained shell and
sidecar outputs, logs, bundles and archive form a retained local build-custody
chain. Validation precedes donor use; a flat bundle inventory is insufficient.
Source changes during the build refuse. This is not remote attestation or a
hermetic build claim; tools/dependencies and the private build-root owner are
trusted. See `docs/signed-updater.md` for exact preparation/validation commands.

Unsigned preparation never signs or executes an app. Optional explicit signing
and real run remain subject to independent review and existing authorization.
The exact HEAD argument identifies source; it cannot establish review approval.
The signed path requires Developer-ID bundles and compares the exact local
candidate archive with trusted HTTPS bytes. No private-key handling or public
feed promotion is added. Actual signed acceptance remains pending.
It observes the NEW shell's version/backend identity and old-shell exit, samples
lease exclusion, retains data and checks ordinary Quit, cold restart and cleanup.
It refuses shipping images before executing unknown CLI arguments. Cleanup observes
Unix socket liveness independently of tmux session count: an empty live server is
still live, connection refusal establishes no listener, and inspection errors or
timeouts retain incomplete acceptance.

Unit/controller/version-probe results are prerequisites only. Independently inspect
actual signed-app success and rollback, invalid/missing/wrong-key/wrong-version
signature refusal, cancellation, active/unknown-work refusal and the full
crash/timeout/I/O matrix. Populated cross-home restore/REVIEW MODE/no-resume, ordinary
production UI consent, reviewed enablement, notarized final release and downloaded
artifact acceptance remain separate gates. Both production flags stay false.
