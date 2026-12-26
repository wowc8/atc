# PR389 bounded staging/native path correction

Status: INCOMPLETE native acceptance; production review gate remains false. No merge/release/key use.

Integrated PR388 fixture-root fix c72a671 via cherry-pick c669a74. Read global evidence/feedback-restore-webview.md and reused its native AX helpers.

Native ReviewSession now permits source overlap only for a canonical direct `$source/.atc-restore-homes/review-<lowercase UUIDv4>` child. All other source descendants, source itself, and ancestors remain rejected. Canonical source/destination and distinct source/destination database inode are required. Existing artifact receipt hashes, no-follow regular/non-hardlinked files, incomplete-stage blockers and independent destination lease remain enforced before candidate startup.

Regression stages under the exact Settings `_destination()` result (HOME=ATC_HOME=source), exercises real read-only candidate inventory, no activation, competing lease rejection, close/reopen, unchanged source DB/staged DB/marker, and changed-artifact rejection. Added arbitrary-descendant and invalid-UUID rejection checks. Focused final run: 1 passed; 57 filtered. Initial run used system Python3.9 and failed import UTC; rerun with explicit build-venv PATH passed. Logs retained separately.

Actual standard Tauri debug bundle rebuilt successfully with explicit local ad-hoc signing config, no updater artifacts. Not Developer-ID/notarization/updater acceptance. bundle.log records success. Backend unchanged, existing frozen sidecar retained.

Fresh actual packaged WKWebView with new disposable HOME/ATC_HOME path-fixed/home and TMUX_TMPDIR /tmp/atc389-path-fixed: Dashboard and Settings opened; native Settings archive path typed, Inspect backup pressed; 2 projects and 1 context returned. Screenshot 02-inspected.png visually inspected confirms actual Settings/preparation/identity and idle zero-session Dashboard. Mapping popup keyboard interaction did not select an option before cutoff. This is unfinished automation, NOT evidence of a universal UI blocker. Native review IPC, staged preservation in this run, actual-button review, review-close/reopen acceptance NOT reached. Gate deliberately not enabled. No new console invoke attempted.

Normal Quit removed app82407/backend82421 and freed8420, but isolated tmux82428/shell82429 survived. Ownership verified via exact HOME/ATC_HOME/TMUX_TMPDIR and Unix socket. Only /tmp/atc389-path-fixed/tmux-501/default killed. No broad teardown source change; leak remains unresolved. Final app/backend/tmux/shell PID and port verification recorded by executor.

External complete run evidence and reusable AX/console/launch scripts: /Users/mcole_studio/AI_Stack/agents/stack_overflow/evidence/restore-webview/path-fixed. Selected screenshot copied alongside this report. Independent review next; full actual native acceptance required before enablement.
