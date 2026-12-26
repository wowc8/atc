# PR390 correction handoff — activation remains disabled

## Scope and dependency
Same draft PR390 / `sol/updater-activation`. Explicit dependency PR388 head `c72a671ca714902e365f8f59936edc86295e3aa6` was normally merged (merge commit `2636a01`); the architecture-doc conflict retained both entries. No main merge, release, feed publication, installed-app operation, production-home access or private signing access.

## Corrections
- Artifact HTTP uses a single native admitted prepare future, not a spawned/detached download worker. Native cancellation signals a oneshot, races the owned HTTP future, and drops that future/response; admission stays closed until completion acknowledges transport disposal. Repeated cancel cannot reopen admission while old work still owns it. Entire check/download operation has a 60-second async deadline.
- Retained artifact buffer is capped at 128 MiB before every append, regardless of Content-Length; oversized declared lengths fail before allocation. Fixed-capacity buffer avoids geometric over-allocation. This bounds application artifact buffering, not all HTTP/TLS/runtime allocations or metadata JSON. HTTPS-only production transport; standard proxy/header configuration is retained. No custom signature implementation: pinned updater 2.14.1 `Update::verify` verifies bounded downloaded bytes, and the exact Update/bytes pair remains in native custody for its verifying `install`.
- Native confirmation carries `candidate_id`, checked against the retained epoch before consuming custody. Commit admission is short and nonblocking; explicit committing state promptly rejects cancel/prepare while the lifecycle runs without holding the candidate mutex. Maintenance ownership uses try-lock. Existing source acceptance gate remains false.
- Frontend coalesces duplicate prepare calls before advancing identity; prepare is disabled while active. Both success/error paths of cancellation are epoch guarded. Original independent deferred-IPC regression source from `evidence/review390/review390-independent.test.ts` is retained as a separate production-hook test file, without weakening original tests.
- Packaging contract now verifies source-gate ordering before candidate consumption/worker spawn, retained false source constant, registration and executable CI coverage, rather than banning registration outright. Executable native gate tests use real disposable resource/database files and a journal mutation closure; both unconfirmed and source-gated confirmed requests leave original bytes/no journal. Additional tests cover stale candidate confirmation and committing/cancel admission.
- Controlled HTTP fixtures test declared oversize, absent length, chunked oversize, repeated actual incomplete-body cancellation and deadline expiry. Server observes EOF before each retry. This is real transport disposal evidence, not a signed remote Update fixture.
- Formatting corrected. CI adds full frontend types/tests and actual desktop-library tests alongside existing full native harness. Full desktop execution exposed two additional test modules' incorrect manifest-relative fixture roots; both now select/validate the checkout root under either Cargo manifest.

## Verification
See `fix390-*.log` alongside this report. Final counts and exact remote CI readback are appended before handoff. Earlier failed logs are preserved rather than relabeled: initial packaging used unsupported system Python (`tarfile.filter` unavailable); corrected supported-Python run passes. An initial cancellation test blocked the current-thread executor by joining its server thread; yielding via spawn_blocking corrected the harness and proves EOF. Initial full desktop runs also exposed the additional fixture-root bugs described above; those were corrected rather than bypassing tests.

## Exact remaining acceptance gates — DO NOT ENABLE
1. Final mutation still must bind `OwnedBackend::verify_group_exit_prerequisite` to the existing desktop exact-child/process-group owner ledger. NativeAdapter resource closure, shutdown acknowledgement and canonical lease transfer do not prove all frozen bootloader descendants exited. No parallel process owner should be invented.
2. `NativeAdapter::finish` remains `finished_restricted_review_owned`: journal, review marker, restricted child and canonical lease remain owned. Lifecycle Complete is NOT ordinary shell restart, new webview/version acceptance, normal runtime resume or normal Quit. Implement and prove selected shell/sidecar replacement, private-generation readiness, normal restart/resume and Quit ownership before activation.
3. Actual signed disposable installed-app download/install remains unaccepted: invalid/missing/wrong-key signatures; interrupted network; supported macOS architecture/layout/Developer-ID/notarization; selected replacement shell/sidecar versions; actual partial-installer failure; rollback failure; changed checkpoints; active/unknown work; concurrent IPC and real-webview candidate-bound confirmation/cancel. Ad-hoc synthetic checkpoint codesign does not establish distribution trust.
4. Multi-artifact rollback/crash reconciliation and privileged installer main-thread behavior remain acceptance work. New candidate-bound IPC is source/tested only; no final ConfirmPopover/install UI is enabled.
5. Fresh independent review and exact-head green CI are required. Local full-suite results are not CI completion or release approval.

## Final local results
- Full actual desktop library: **63 passed, 0 failed** (50.03s), including all 5 updater regressions. Compile-only TAURI_CONFIG excludes external sidecar/frontend build; no installed app launched.
- Full native harness initial corrected-dependency run: **55 passed, 0 failed**, 0 doc tests; final rerun after both-manifest root fixes is retained separately.
- Full frontend: **40 files / 280 tests passed**, including the two original independent regressions; TypeScript noEmit exit0.
- Packaging: **16 tests passed** on supported Python. cargo fmt --check and git diff --check pass.
- New remote CI runs are pending at publication; no green-CI or approval claim.

Final both-manifest rerun: native harness **55 passed, 0 failed** (15.88s). All final native/desktop runs exited0. Source correction commit: ed970d5c872f16fb6525b9408eaf367199c9c4fa.
