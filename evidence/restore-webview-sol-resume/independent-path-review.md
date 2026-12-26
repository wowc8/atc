# PR389 independent bounded path-contract review — 2026-12-26 17:07 UTC

## Verdict: APPROVE bounded source correction; NO native/package acceptance

No blocking defect found in correction `fb60e76dab36648b94910ee9e5a652da8f0c0d2c`, as integrated unchanged in `dd83596ea7b3074e39f5476e06f5e368df5b76c9`. This is a narrow source/path-contract verdict, NOT approval of all PR389, merge, UI enablement, release, native descriptor custody, teardown, or real restore. Parent retains packaged testing and dirty updater-supervisor ownership. No app was launched, no packaged test competed, no source/index/branch/remote was changed.

## Exact provenance

- Read coordinating `evidence/feedback-next-gate-1703.md` and required ATC skill plus independent-fixed-review reference.
- Actual source checkout: `/Users/mcole_studio/AI_Stack/agents/stack_overflow/atc-restore-webview-sol`.
- Origin fetch/push: `https://github.com/wowc8/atc.git`.
- Local HEAD initial and final: `dd83596ea7b3074e39f5476e06f5e368df5b76c9`; clean `git status --porcelain` both times.
- Correction parent: `c669a741752a71421dd206e21e0e69342a164a27`.
- Fresh GitHub PR389 reads, including 17:07:09 UTC: OPEN/DRAFT, branch `sol/restore-webview`, base `main`, remote head `fb60e76dab36648b94910ee9e5a652da8f0c0d2c`.
- Fresh remote main: `768eeb6a724746bac0bc3f180f03b3f93d19d947`.
- `git merge-base --is-ancestor` succeeds for correction→integrated and current remote main→integrated. `git diff --exit-code correction integrated -- src-tauri/src/review_activation.rs src-tauri/src/review_activation_tests.rs` succeeds, initially and finally. Production/test delta therefore applies identically at both reviewed identities.
- Focused correction `git diff --check` succeeds. No fresh full CI claim; remote correction checks must not be attributed to unpublished integrated HEAD.

## Complete correction review and contract

Reviewed both complete source/test diffs and all seven added evidence artifacts (six textual artifacts plus the PNG viewed directly). The historical screenshot shows idle Dashboard and Settings archive inspection with 2 projects/1 context, choices still unselected; it is NOT a staged inventory/native acceptance image. Earlier author Python3.9 failure and later author 1-pass/57-filtered logs remain historical author evidence, not independent test runs.

### Path and source-home safety

`src-tauri/src/review_activation.rs:32–71` grants a single overlap exception: the direct canonical `$source/.atc-restore-homes/review-<lowercase UUIDv4>` child. UUID separators, hex alphabet, version and variant match backend `recovery.py:31` and frontend `RestoreWizard.tsx:54–58`. Parent equality excludes intermediate/deeper descendants. Source itself, ancestors and arbitrary descendants remain denied. Canonical equality of BOTH source and destination rejects directory symlink aliases and namespace symlink redirection; device/inode comparison rejects source DB aliasing, including hardlinks and symlinks to source DB.

Terminology matters: these review homes are siblings of each other inside a dedicated private namespace; when HOME=source the namespace is a descendant of source, not a filesystem sibling of source. When HOME and ATC_HOME are disjoint, existing disjoint/sibling destination support remains intact. The exception does not permit arbitrary descendants. No source lease transfer or source DB write was introduced.

### UI/backend/native alignment and existing safety ordering

- Backend `src/atc/api/routers/recovery.py:62–70` supplies the canonical HOME-based destination; `:117–169` compares the exact approved destination, requires owned nonsymlink 0700 namespace, validates/locks ownership lock and returns persisted review identity with activation false.
- `src/atc/backup/staging.py:205–292` refuses preexisting targets, uses exclusive private publication, persists incomplete/reservation blockers, copies/transforms a disposable DB, publishes persistent review marker and receipt, then clears only incomplete/reservation markers on success.
- Frontend `RestoreWizard.tsx:117–133,177–186` enforces staged home equality with the plan and passes the backend-selected home into the review flow. `RecoveryActivation.tsx:5–21` invokes the registered typed-inventory command with that home; `:29–53` deliberately retains `accepted=false` and disabled packaged activation.
- Native `lib.rs:9–34` requires confirmation and single review session; `native_adapter.rs:137–164` obtains source from owned maintenance journal and calls production ReviewSession, without moving its source ownership.
- `review_activation.rs:77–85` retains incomplete-stage, sibling reservation and destination maintenance-intent blockers (symlink presence included). `:86–104` retains independent no-follow regular/non-hardlinked destination lease. `:105–175` retains no-follow regular/non-hardlinked receipt/artifact validation and artifact binding before `Candidate::start_existing` at `:178–185`. Persistent review identity is read at `:176`; close does not remove the marker. The correction changes none of this ordering.
- Security model remains trusted same-user filesystem/exclusive offline staging ownership (`recovery.py:1–5`, `staging.py:208–211`), not a new guarantee against a malicious same-UID concurrent directory replacement adversary.

### Regression assessment

`review_activation_tests.rs:30–51` now stages in the actual allowed namespace and directly asserts equality with production Settings `_destination()` under HOME=ATC_HOME=source. Existing real worker inventory, activation=false, destination lease exclusion, close/reopen, source/staged DB and persistent marker preservation, and modified-artifact rejection remain (`:96–137`). New negatives cover source, arbitrary descendant and malformed UUID (`:84–95`). Regression does not itself cover the whole symlink/non-v4/deeper-path matrix; independent focused probes below add boundary evidence without claiming whole-session coverage.

## Independently executed verification

Provenance was established before execution. No approval denial occurred and no bypass/retry around a denial was attempted.

Command: `/opt/homebrew/bin/python3 /tmp/feedback389-independent-path-probe.py` (exit 0). Driver compiled the exact unmodified production path-gate slice `review_activation.rs:32–71` using `/Users/mcole_studio/.cargo/bin/rustc --edition=2021`; toolchain `rustc 1.95.0 (59807616e 2026-04-14)`. It wrapped that slice in a standalone function returning success immediately after the DB alias guard; this intentionally does NOT execute receipts, lease, Candidate, HTTP or native app. All filesystem fixtures, compiled program and HOME/ATC_HOME/TMUX_TMPDIR were confined to a unique `TemporaryDirectory(prefix='atc389-review-')`, removed automatically after success. No app, tmux server or background worker was started.

**15/15 focused path-gate probes passed:** exact Settings descendant accepted; source rejected; ancestor rejected; arbitrary descendant rejected; malformed UUID rejected; non-v4 rejected; invalid variant rejected; uppercase UUID rejected; deeper descendant rejected; disjoint sibling retained; source symlink alias rejected; destination symlink alias rejected; source DB hardlink rejected; source DB symlink rejected; missing destination DB rejected.

This is independently executed exact-slice boundary testing, NOT the full production ReviewSession integration test or either Cargo manifest suite. Supported `/opt/homebrew/bin/python3` is Python 3.14.4 but lacks pytest, fastapi, pydantic and aiosqlite; no dependencies were installed or owner environment changed. System python3 resolves to `/usr/bin/python3` and was not used for fixture execution. Python startup emitted preexisting `sitecustomize` `ModuleNotFoundError: hermes_constants`, but driver and rustc probes completed successfully, exit 0. No claim that dependency-bound backend or full native suite passed independently.

## Remaining gates / files / cleanup

No defect line reference requiring correction was found in this bounded diff. Coverage limitations and unavailable full integration are explicit above. Parent still owns actual packaged archive→mapping→staging→registered native review→typed inventory/navigation→close/reopen/preservation acceptance, publication/exact integrated-head CI, and separate lifecycle teardown resolution. This review does not close any of those gates.

Only durable output is this report. Temporary probe driver `/tmp/feedback389-independent-path-probe.py` was created solely for this review and removed after execution; its unique fixture tree and binary were automatically deleted. No source edits, merge, push, release, real restore, service restart, secret access, shared completion-ledger write, or updater-supervisor interaction. Existing ATC skill already covers this workflow; no skill mutation needed.
