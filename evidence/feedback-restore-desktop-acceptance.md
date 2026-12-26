# Desktop restore acceptance — partial blocker correction; NOT ENABLED

## Fresh bounded continuation
- Owner Sol, branch `sol/restore-desktop-acceptance`; prior head `46ad3dc`. Current fetched main `63c72e63aacfdf6466c085286ebbb8aff68f3c21`. Main's application tree matches the prior branch except the earlier diagnostic test/report changes. No merge, release, production home, key access or normal-agent restart.
- Durable logs: `/Users/mcole_studio/AI_Stack/agents/stack_overflow/evidence/restore-desktop`.

## Corrected blockers and fresh evidence
1. Exact NPM updater declaration and npm lock now `2.14.1`, matching already exact Rust declaration and Cargo lock `2.14.1`. Rust files need no dependency edit. Used npm install --save-exact, consistent with pinned native dependencies; no blanket update.
2. `measure-handshake.py` invokes actual frozen sidecar with inherited lease/channel/listener, no source PYTHONPATH in child. Measured handshake **7.925 seconds**, ready=true, stop ACK, exit0, empty stderr (`handshake-measure.log`). Original fixed two-second controller failure was persisted in `native-review-raw.log`; not a signing diagnosis.
3. Candidate now has one absolute capped 30-second startup budget (appropriate to frozen extraction/import). No identity/generation/capability/auth changes. Stop and HTTP transaction budgets unchanged.
4. `startup-regression.log`: **7 passed**, including readiness delayed beyond old two seconds, bounded hanging startup, foreign identity refusal, exact-worker death/descendant refusal, trickled stop deadline, typed inventory.
5. `frozen-controller-fixed-rerun.log`: **1 passed**, actual bundled frozen sidecar through ReviewSession; typed inventory, activation_allowed=false, competing lease exclusion, close/reopen, unchanged source/staged DB + persistent marker, artifact tamper rejection. Expected competing-lock traceback is refusal evidence. Initial rerun used Python3.9 and failed fixture setup (`frozen-controller-fixed.log`); explicit project venv PATH corrected this without product changes.
6. `frontend-fixed.log`: fresh tsc/Vite build passed. Existing chunk/dynamic-import warnings remain.
7. `standard-build-fixed.log`, `standard-build-fixed-exit.txt`: standard **tauri build --debug --bundles app** command passed, including version check and normal bundling, with explicit local diagnostic configuration `{"bundle":{"macOS":{"signingIdentity":"-"},"createUpdaterArtifacts":false}}`. No direct Cargo+bundle substitution this time. This is NOT unmodified Developer-ID/updater-signing/notarization acceptance. No private key used. Deep/strict codesign verification passed.

## GUI prerequisite and unfinished gates
- 8420 listener probe was free; fixed8420 is acceptable for an owned serial disposable test. The previous report's assertion that broad routing work was necessary is withdrawn.
- Inspection found `src/atc/api/app.py:440-467,522` unconditionally schedules normal `_auto_start_tower()` without checking `tower.enabled`/`tower.auto_start`. A no-project fresh DB skips it, but config flags alone do not establish all requested normal autostarts disabled. Resource/GitHub/memory startup also remains normal lifespan behavior. No normal packaged GUI was launched under an unverified disabled-autostart claim.
- No real-webview archive→map→stage→confirm/open native IPC, native screenshot acceptance or GUI lifecycle acceptance completed in this timebox. Controller success is explicitly not a substitute.
- RecoveryActivation stays `accepted=false`, unchanged. No enablement, merge or release authorization.
- Next: establish a verified disposable normal fixture with all agent autostart paths denied/disabled; launch final bundle with disposable HOME, ATC_HOME, TMUX_TMPDIR and 8420 verified free; exercise actual webview/native IPC and inventory plus close/reopen/source-preservation; inspect meaningful screenshots; only then enable UI, followed by independent review and pinned rerun.

## Cleanup and publication
- Managed build/test processes completed. No GUI app was launched. Measurement worker ACKed stop and exited0; successful controller test removed its owned fixture. Earlier failed fixture setup can leave diagnostic temp directories (no candidate spawned).
- Preserve initial failed logs; do not replace them with passing results. Publication/head/cleanup readback is recorded separately in this evidence directory.
