# Webview recovery acceptance — draft, activation remains fail-closed

## Isolation and scope
Sol owns `sol/restore-webview` in `atc-restore-webview-sol`; PR388's worktree is untouched. Requested base text combined PR388 with its SHA: actual verified base is `7fb3df0faa0a18db7f3a6d89802d74a3420239a4`.
No merge, production credentials, release signing keys or production agent launch authorized/performed.

## Startup correction
- Failing test first: executing the actual parsed production lifespan callback with user projects yielded **3 failed / 1 passed** before the fix (`autostart-red.log`). This is not a copied simulation and not complete lifespan acceptance.
- Callback now honors both `tower.enabled` and `tower.auto_start`. Enabled+auto_start true preserves existing idle/project/restored-session checks and background behavior. Explicit manual Start semantics are unchanged.
- Found a second bypass: TowerPanel automatically called `/tower/start` independent of backend configuration. Status now exports authoritative `auto_start_allowed`; frontend waits for true before automatic start (unknown/disabled fail closed). Config false does not disable deliberate manual Start.
- Fresh callback/status plus adjacent lazy-start checks: **12 passed** (`autostart-green.log`). Ruff changed-file checks passed. Restored-review code and activation gate are unchanged: restored agents never resume.

## Packaging and native acceptance status
Durable evidence: `/Users/mcole_studio/AI_Stack/agents/stack_overflow/evidence/restore-webview`.
- Built actual PyInstaller sidecar from this owned source using established `scripts/build_sidecar.sh`, reused declared build venv; Python3.14.4, arm64, PyInstaller6.22.3. Existing sitecustomize hermes_constants warnings are recorded.
- Fresh frontend tsc/Vite build passed (see frontend-build.log); node_modules and Rust target caches copied into owned worktree, not shared writable links.
- First standard Tauri command ran from frontend directory and aborted because Tauri project discovery requires repository root. Preserved failure `standard-build.log`. Root-cwd standard build retry is tracked separately; no Cargo+bundle substitution.
- Local diagnostic bundle uses standard Tauri `build --debug --bundles app` with ad-hoc signing and updater artifacts disabled. This is not production signing/notarization or release acceptance.
- Packaged webview, archive/map/stage/confirmation/native IPC, typed inventory, close/reopen and source/staged hashes remain separate required gates. They are NOT established by these unit tests. Activation stays disabled until exact candidate packaged acceptance succeeds; no gate flip or mocked IPC.

## Final bounded native result
- Root-cwd standard Tauri build **passed exit0** (`standard-build-retry.log`). Deep/strict bundle signature verification passed. Bundle executable hashes recorded in `bundle-sha256.txt`.
- Launched exact newly built bundle twice, disposable HOME + ATC_HOME + short isolated TMUX_TMPDIR, cwd `/`, fixed8420 verified free before each launch. Automatic packaged sidecar health succeeded, authoritative `auto_start_allowed=false`, zero sessions created, normal Quit exit0 and8420 free afterward (`native-report.json`). No mock IPC or source-backed substitute.
- Visually inspected `01-dashboard.png`: meaningful complete native Dashboard, Idle Tower, zero sessions/projects. `02-settings.png` was also inspected and **rejected as Settings evidence**: it still shows Dashboard with highlighted gear. OCR text-target Settings could not locate icon; alternative cliclick gear-coordinate interaction did not open panel before capture. Native accessibility inspection *did* expose the WKWebView subtree (saved in native-report.json); Settings gear is anonymous button4 in the header group. This is an unfinished automation step, not an authentication/console blocker or proof Settings is broken. Next use AXPress on that actual button; then real archive/map/stage/confirmation/native invoke.
- Therefore archive→map→stage→confirmation, typed native inventory, close/reopen and source/staged preservation are **unexecuted**, and recovery activation remains disabled. No claim of complete recovery acceptance.
- Normal Quit leaves the owned empty tmux server (PID75891) and shell (75892): verified disposable HOME/TMUX_TMPDIR plus exact Unix socket. Additional targeted `tmux -S /tmp/atc-webview-sol/tmux-501/default kill-server` removed both; independent ps confirmed neither exists,8420 remained free. Other tmux servers untouched. Normal Quit is not full tmux lifecycle acceptance.
- Candidate artifact was built before report/test-format-only commit; runtime inputs unchanged. No production signing/updater keys used. Draft PR389, no merge/release.

## Evidence and follow-up
Inspected native images: external evidence root `01-dashboard.png`, `02-settings.png` (the latter rejected for Settings claims). Full screenshot paths and AX/native lifecycle report remain under the durable evidence directory above. No console/network capture instrumentation was installed; those surfaces are unverified. Remaining mandatory gate is actual native Settings staged-review workflow, followed by enablement only after that exact packaged path passes.
