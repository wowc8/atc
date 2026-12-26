# PR389 real native webview acceptance — resumed

**BLOCKED / INCOMPLETE. Keep production gate false; do not merge as accepted.** Tested source efa1cfdb0df612a3e0dbb8ca32bc0eb8138dc595 using its completed standard Tauri debug app. No duplicate build; initial process/log inspection found no active owned build/app and8420 free.

## Fresh real-app results
- Disposable HOME/ATC_HOME `evidence/restore-webview/resumed/home`, TMUX_TMPDIR `/tmp/atc389-resume`, cwd `/`, packaged frozen backend only. Tower disabled + auto_start false; provider commands /usr/bin/false. No production data, keys, release or agent execution.
- Actual WKWebView AXPress opened Settings (header button4). Visually inspected `03-settings.png` confirms real Settings and short Backup/Restore copy.
- Created a separate synthetic archive (2 projects, 1 path context, one historical Ace). Through actual native Settings: typed archive path → Inspect backup → map p to disposable local repo and detach q → Review restore plan → explicit approval → Create review home. Native screenshot `13-staged.png` visually inspected: map/detach choices, consent, created home, generation, verified2projects, restored agents never resume.
- Confirmed read-only review checkbox; actual Open button remained disabled (`false` AX enabled state). Production `accepted=false` unchanged.
- **Explicit test-only/unshipped continuation:** opened actual app's Web Inspector Console and called real `window.__TAURI_INTERNALS__.invoke("recovery_review_open", {home, confirmed:true})` using the staged home read from the actual DOM. No mocked IPC, source server, binary edits or gate edits. Verified registered native command in src-tauri/src/lib.rs before invocation. Harness and exact JS retained in resumed/console.py and last-console.js.
- **Actual native command rejects with `review_home_invalid`.** `15-native-result.png` visually inspected shows actual console rejection. Native typed inventory and review-close/reopen were **NOT REACHED**; harness stops on first failure. Console also contains transient health/WebSocket connection failures, so no clean-network claim.
- Concrete mismatch: wizard stages under source `$ATC_HOME/.atc-restore-homes/review-*`, while `src-tauri/src/review_activation.rs:35` rejects `destination.starts_with(source)`. This is a product path-contract blocker, not inability to automate native UI. Preserve ownership protections; reconcile staging location/native contract before rerun, rather than flipping acceptance gate.

## Preservation and cleanup
`resumed/report.json`: synthetic source archive+DB hashes unchanged; every pre-invocation staged file hash unchanged; source sessions0. Persistent `.atc-review.json`, mapping audit, source.db, atc.db and activation receipt retained. Full runtime/no-autoresume native inventory assertion remains blocked because review open failed.

Normal Quit requested via owned capture helper; app and packaged backend exited. Owned tmux77156/shell77157 survived normal Quit: verified exact disposable HOME/TMUX_TMPDIR and Unix socket, then targeted `/tmp/atc389-resume/tmux-501/default kill-server`. Independent ps confirmed app77078/backend77095/tmux77156/shell77157 absent;8420 free. Other tmux servers untouched. This manual cleanup is not a full normal-Quit lifecycle pass.

## Evidence
External durable root: `/Users/mcole_studio/AI_Stack/agents/stack_overflow/evidence/restore-webview/resumed` (AX dumps, screenshots, exact native-console attempt, fixture/source manifests, report and logs). Only03-settings,10-map,13-staged,15-native-result visually inspected this pass; other captures are not asserted visually accepted. Selected inspected images and report copied into PR evidence directory for durable GitHub links. No source changes or enablement variant shipped. No merge/release.
