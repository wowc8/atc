# PR #394 — signed harness CI coverage repair

## Change and ancestry

Work was isolated in `atc-394-ci-sol` on `sol/394-ci-coverage`, created from reviewed head `3f34fea86d0dce97ca7468a72e47d90408e17177`. The original `atc-signed-fixture-sol` worktree and its other worker's untracked packaged fixture/evidence were not modified or staged.

Merged current `origin/main` (`01ca134c11d31a35fcfb0f0fb8e48fdee8cb26e6`, #389) using a two-parent merge, not rebase/squash. Merge commit `ff53ca3e336aa940a7d48f8a95234a3cfb889dfe` retains both that main and the reviewed #394 head as direct parents. No PR merge is authorized or performed.

## Meaningful PR coverage

Added `.github/workflows/signed-harness.yml`, a macOS `pull_request` workflow with filters for `scripts/signed*`, nested verifier sources, `tests/native-signed/**`, native-maintenance dependencies, managed fixture child, desktop sources/configuration and the workflow itself. It also supports manual dispatch without any signing inputs.

The job checks the Python fixture syntax, builds the verification-only tool with `--locked`, compiles **all** native signed fixture test code with `cargo test --locked --no-run` (including the ignored authorized positive), and executes the specifically named secret-free native rejection test.

Added `tests::native_unsigned_rejection_preserves_bundle` in `tests/native-signed/lib.rs`. Using the production public updater configuration and pinned actual updater API, it checks missing/invalid signature rejection by `Update::verify` and `Update::install`, interrupted native download, every disposable app file remaining byte-identical, absence of a maintenance journal, and temporary-root cleanup. Ad-hoc codesign uses `--sign -`; no identity/private updater signing key is required.

## Secret boundary

The PR workflow has only `contents: read`, checkout credentials are not persisted, and it references **no secrets, protected environment, signing custody or `pull_request_target` event**. No private key or password was read or printed. It never executes the signing Python fixture or the ignored authorized positive test. There is no new signed CI job: any future authorized signing must remain in a separately reviewed protected workflow/environment, never a PR runner.

Existing authorized local positive native install/activation/rollback/Quit evidence remains separately documented in `evidence/feedback-native-signed-fixture.md`; it was not rerun and is not represented as new-head CI evidence. Production acceptance remains disabled; production updater code/configuration is unchanged by this repair.

## Observed local verification

- Locked offline native compile: PASS, including ignored positive fixture.
- Exact secret-free native negative test: **1 passed, 0 failed**, 0.07 seconds; initial build 14.15 seconds.
- Locked offline verification-only Cargo build: PASS.
- Python fixture syntax compile: PASS (no fixture execution).
- Workflow YAML parsing and read-only/no-secret/no-privileged-event assertions: PASS.
- `cargo fmt --check`, `git diff --check`: PASS.
- Both reviewed head and current main ancestry checks: PASS.

The native compile used the explicit existing `atc-updater-activation/src-tauri/target` cache after checking no active Cargo/rustc worker; no other worktree's source was edited. CI uses its own explicit workspace target directory. Two existing dead-code warnings in imported maintenance modules remain.

## Gate

Source approval on the previous head and local success do not establish green CI on this new head. The new workflow is intended to remove the zero-check gap, not bypass it. Publication must read back PR head, check-runs, combined status and Actions runs; pending/absent/failed checks remain a merge hold. Follow-up remote check observation is published as a #394 comment. **No merge, release/feed publication or acceptance enablement.**
