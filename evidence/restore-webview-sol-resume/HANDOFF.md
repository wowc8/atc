# PR389 Sol bounded continuation — 2026-12-26 19:17 UTC

## Verdict: INCOMPLETE native acceptance — do not merge or enable

Source published: `dd83596ea7b3074e39f5476e06f5e368df5b76c9`, branch `sol/restore-webview`, PR389 OPEN/DRAFT. `git push origin HEAD:sol/restore-webview` succeeded and remote head was read back. Exact-head CI has started (two release-contract jobs passed at first read; remaining jobs running). No production restart, key changes, release, merge, or feature enablement.

## Reconciliation and findings

Initial worktree clean and three commits ahead. Retained disposable native fixture was still running: launcher83912/app83913/sidecar83917+83919/tmux84233/shell84235. No other writer/build was found for this checkout. Reused it rather than launch a competing fixed-port fixture.

The path-contract fix ALREADY EXISTS in fb60e76 and is unchanged in integrated dd83596. No duplicate product patch was warranted. It permits only the canonical direct `.atc-restore-homes/review-<lowercase UUIDv4>` descendant and retains other overlap/alias rejection, receipt checks and destination lease. Independent bounded review `evidence/feedback389-path-review-1707.md` APPROVED only that correction with 15/15 independently executed path probes. This is NOT independent approval of the entire PR or native lifecycle.

**Interrupted native work DID produce results.** Recovered `path-fixed/continuation-10-native-result-ax.txt` and exact `continuation-last-console.js`: actual WKWebView registered `recovery_review_open`, close, reopen, close returned supported typed inventory. Both boots: review mode, runtime_enabled=false, activation_allowed=false; 2 projects, 1 context, 1 historical session; distinct boot IDs and unchanged generation/instance. These are real native IPC, explicitly test-only Web Inspector invocation, NOT actual production Open/Close button acceptance. Earlier console mapping/consent also used DOM events; do not relabel this continuation as a clean ordinary-user wizard run.

Fresh `python3 evidence/restore-webview/path-fixed/sol-verify.py` **9/9 checks passed**: recovered typed inventories restricted and counted correctly, distinct boot, close/reopen, six source/staged file hashes unchanged against pre-invocation baseline, source session count0, mapped p and detached q in staged DB. This is fresh preservation verification of recovered IPC, not a newly completed wizard run. A console re-execution was attempted; extracted visible result still had historical boot IDs, so fresh IPC execution is NOT claimed. Preserve that attempted capture separately.

Source audit found `frontend/src/components/settings/RecoveryActivation.tsx:30` still accepted=false, and the component currently has **no Close review control** (it only renders Open and inventory). Native close/reopen support does not by itself complete the requested Settings lifecycle. No unaccepted control was enabled.

## Screenshots actually inspected

- `path-fixed/sol-resume-01-current.png`: meaningful real native Settings + Web Inspector; successful typed inventory and close_reopen=true visible; not actual-button acceptance.
- `path-fixed/continuation-07-staged.png`: inspected and EXCLUDED as staged visual proof: inspector obscures the staged UI; historical HTTP400/WebSocket and selector TypeErrors visible. Filename is not acceptance.
- `sol-resume-02-fresh-ipc.png`: captured but NOT visually inspected and NOT claimed as fresh IPC success.

AX/screenshot instrumentation only; no comprehensive clean-console/network claim. Prior failures remain retained.

## Verified cleanup

`python3 evidence/restore-webview/path-fixed/sol-cleanup.py` requested normal Quit through the existing launcher's stop/finally path. Launcher/app/both sidecars exited; **tmux84233 and shell84235 survived normal Quit**. Exact disposable HOME/TMUX_TMPDIR ownership was checked, then only `/private/tmp/atc389-path-fixed/tmux-501/default` was killed. Final independent PID checks: all six absent, port8420 free. `sol-cleanup.json` records normal vs manual cleanup separately. Normal Quit full lifecycle FAIL remains open; unrelated tmux untouched.

Disposable HOME=ATC_HOME: `/Users/mcole_studio/AI_Stack/agents/stack_overflow/evidence/restore-webview/path-fixed/home`; TMUX_TMPDIR `/tmp/atc389-path-fixed`. Persistent review home remains `home/.atc-restore-homes/review-be6eec9f-38fd-4b4b-9d3d-91ff45b18e8d`; no real data used. Do not relaunch `launch.py` blindly: remove only its known owned `stop` marker first and confirm8420 is free.

## Exact remaining gates / next owner

1. Independent reviewer must review published integrated head + recovered IPC/preservation evidence; existing approval covers path correction only. No independent review tool is exposed to this subagent, so full review is explicitly handed to coordinator and not fabricated.
2. Implement production Settings close/reopen state/error controls, with focused frontend tests, without globally enabling unaccepted activation. Build a clearly test-only acceptance variant only after required underlying native gates are accepted.
3. Fresh actual Settings inspect synthetic archive → map p/detach q → consent → stage → actual Open button → visible typed inventory/navigation → actual Close → Reopen; preserve source archive/source/staged hashes and no-autoresume assertions. Do not substitute console for final button gate.
4. Resolve verified ordinary-Quit tmux/shell leakage and obtain clean app/sidecar/tmux/shell/socket teardown without manual intervention. Coordinate with separate updater-supervisor owner; do not overwrite their dirty work.
5. Exact-head CI, independent full review, and postmerge/native rerun before any authorized merge. Developer-ID/notarized downloaded package and updater acceptance remain separate and untested here.

External evidence root: `/Users/mcole_studio/AI_Stack/agents/stack_overflow/evidence/restore-webview/path-fixed`. New files: sol-verify.py, sol-verification.json, sol-cleanup.py, sol-cleanup.json, sol-fresh-ipc.json (historical result recovered during attempted rerun), sol-resume-01-current.{png,json}, sol-resume-01-current-ax.txt, sol-resume-02-fresh-ipc.{png,json}, sol-resume-02-fresh-ipc-ax.txt. Shared prior console JS was re-saved byte-equivalently by its existing driver. Product source unchanged; integrated source publication and truthful evidence reconciliation are the completed work.
