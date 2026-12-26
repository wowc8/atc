# Restore activation — bounded partial draft

Base PR384 `900cc1b9db8b1cc21227d3e3c8219267b4a52642`, isolated `sol/restore-activation`; dependency review pending. No main merge, release, keys, production runtime or restored-agent resume.

## Implemented
- Separate native `recovery_review_open` explicit-confirmation blocking command and `recovery_review_close`. Existing source adapter/private ownership preflight retained, never transferred to destination. Destination canonical lease uses the same external `.atc-backend-<name>.lock`, nofollow, regular/single-link/device/inode validation and nonblocking flock. Separate session retains destination descriptor throughout owned child lifetime.
- Native opens the actual selected trusted-command restricted worker at destination, preserving its existing review marker and UUID identity; separate native generation remains attested. Exact native-bound ephemeral HTTP listener, inherited descriptor, private capability and native inventory fetch reused, never public port discovery. No live DB replacement, migrations or restored runtime in activation.
- Completed staging publishes local SHA256 receipt binding source.db, mapped atc.db, mapping audit and persistent marker before clearing blockers. Native refuses changed files, incomplete staging, unresolved intent and source/destination overlap. Old homes without receipts fail closed, not silently adopted.
- Settings prepared-home result now includes explicit destination confirmation, disabled packaged-acceptance gate, status and recovery-guide navigation. It does NOT misleadingly enable a stub: underlying command exists, but packaged acceptance is still missing.
- Candidate drop revokes native capability and kills/reaps a still-running exact owned direct child group; startup failure does not restore or modify either home's data.

## Evidence
- Focused native source integration: 1 passed after initial failure. Uses disposable exact-schema SQLite source and staged DB, existing marker/receipt, actual Python restricted HTTP worker, native inventory, competing destination lease refusal, both DB/marker preservation and modified audit refusal. Fixture audit is synthetic, not complete archive-to-mapped-home end-to-end coverage.
- Initial native failure `candidate_readiness_failed`: exposed that worker required transaction intent and synthetic generation; added explicit staged review protocol identity handling. Test invocation corrected from module lacking main to actual worker entry.
- Python staging/wizard tests: 39 passed (one existing Starlette warning).
- Frontend RecoveryActivation + RestoreWizard: 18 passed. Confirms confirmation never bypasses packaged gate.
- Real Tauri lib cargo check passed using `TAURI_CONFIG` externalBin=[] and frontendDist=../frontend, existing isolated /tmp/atc-bundle-checkpoint-desktop-target. This is compile evidence only, not bundle/sidecar acceptance.
- Logs copied alongside report; no all-suite/CI/packaged claim.

## Not complete / review blockers
This is NOT a finished user-enabled activation delivery. Packaged PyInstaller inheritance/signature/layout acceptance missing, so Settings remains deliberately disabled. Preexisting staged homes without new receipt require separately reviewed receipt migration; none is auto-generated. Full real archive/mapping stage -> actual Tauri command -> webview navigation -> owned HTTP E2E and startup/stop fault matrix still required. Native source harness tests ReviewSession, not Tauri invoke itself. No crash reconciliation or Windows command portability acceptance. Hashing currently reads each file whole into memory; bounded streaming should precede enablement. Trusted stable same-user ancestors assumed; not hostile concurrent same-UID mutation protection. Close currently drops/kills rather than exposing acknowledged orderly stop status; stop uncertainty needs stronger retained-lease handling before enabling. No runtime resume or update/install gate changed.
