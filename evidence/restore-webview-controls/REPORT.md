# PR389 Sol Settings lifecycle continuation

**INCOMPLETE native acceptance. No merge, production enablement, keys or release.**

## Recovered before rerun
At entry, local and published head were d6a964b9675d9fe727e87a178d05ed498acf3d27; worktree was clean. Prior worker already published its integration and evidence, and stopped its disposable app/backend/tmux fixture. Files under external `evidence/restore-webview/path-fixed` and PR comments were inspected before any launch. No ATC app/backend from that fixture was running. Unrelated tmux processes were not touched.

The fb60e76 path-contract fix already exists. Previous recovered IPC establishes real registered native open/close/reopen with restricted typed inventory and preservation, NOT ordinary Settings-button acceptance. The previous screenshot named staged was explicitly rejected; do not reuse it as stage proof. Original feedback-restore-webview.md is historical failure evidence, superseded by the path fix and subsequent scoped IPC evidence.

## Bounded product correction
RecoveryActivation previously had no Close control. Added a separately testable lifecycle control component, production wrapper still passes accepted=false without an environment/user toggle. Controls serialize open/close, keep inventory on close failure for retry, remove stale inventory only after successful native close, offer explicit Reopen, and bind consent to the selected home. Native open/close commands and ownership/path policies are unchanged. This is local component lifecycle state, not durable native-session reconciliation after navigation/remount.

Regression-first test run failed before implementation (retained red.log). Focused final run: **23/23 tests passed** across RecoveryActivation (2), RecoveryReviewControls (4), RestoreWizard (17). Frontend TypeScript/Vite production build and changed-file legacy ESLint both passed. Build retains static/dynamic-import and chunk-size warnings; lint has only the legacy eslintrc deprecation warning. No clean native console/network claim. `historical-native-ipc.png` was individually visually inspected: actual Settings plus Inspector JSON shows restricted inventory, distinct boot IDs and close_reopen=true; it is NOT evidence of the new controls or a fresh native run.

Native transport is mocked in these component tests and must not be described as fresh packaged acceptance. The fixture uses only synthetic /disposable/review paths.

## Remaining acceptance / review
A fresh actual packaged Settings archive -> map/detach -> consent -> stage -> Open -> typed inventory/navigation -> Close -> Reopen workflow has NOT run in this continuation. No acceptance-enabled native variant was built or shipped. Production gate remains false. Native remount ownership reconciliation and normal-Quit tmux/shell leakage remain open; separate supervisor work must not be overwritten. Independent exact-head source review and native acceptance are mandatory before merge. Previous bounded independent approval covers only path correction, not these lifecycle changes.

## Screenshot policy
This report is persisted BEFORE screenshot/vision calls. Any copied prior screenshot is historical IPC evidence only, individually inspected and labeled, not evidence of new UI controls or a fresh wizard run. No fresh native screenshot or clean console/network claim is made.

## Execution issues
Initial evidence-directory creation accidentally used frontend-relative evidence while redirections targeted repository evidence; commands did not execute on that attempt. The red log was moved into the correct repository evidence directory, the empty accidental directories removed, and unchanged commands rerun successfully. One unused patch attempt against /tmp/nonexistent failed without modification. No screenshots tool received a list in place of its string image path.
