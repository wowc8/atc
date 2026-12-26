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

## Bounded handoff
Managed process state/logs and final native outcome will be appended before handoff. Eight-minute scope means uncompleted acceptance stays explicitly blocked, not inferred from historical controller tests. Do not merge or enable activation based on this draft.
