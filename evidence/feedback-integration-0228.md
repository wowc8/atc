# PR401 + PR378 isolated integration — 0228

Started 2026-12-27T02:27Z. Author integration only; **NOT independent approval, main merge, release, or full activation acceptance**.

## Immutable inputs / isolation

Remote refs freshly verified with git ls-remote:
- main `f5ae55fceb1afafb8a70bd930accd58254e26537`
- PR401 `2c6515a1d22be02901e4971b6f07e1d85af8bea7`
- PR378 `46a9c79348c69f6d38be593bcbca268842a4bea3`

Read feedback-independent-0219.md first, including all four conflict descriptions. New worktree `atc-integration-0228-sol`, branch `sol/restore-intent-integration-0228`, created at verified main, fast-forwarded to pinned401, then normal no-ff merged pinned378. Source worktrees/branches and unrelated generated targets untouched. Publication identity pending below.

## Inherited versus new

Inherited complete PR401 stack (including retained destination group stop and explicit abort), complete PR378 authenticated signed-update replacement, dual-root JSON/cleanup refusal and existing tests. No source changes in inherited Rust lifecycle modules.

New resolutions:
1. app.py: preserve private restored dispatch before ordinary startup, plus378 explicit authenticated factory lease threading/repeated gates.
2. review.py: universal intent/cleanup gate remains unconditional; only construction-scoped restored authority skips incomplete staging guards. Home mismatch remains refused.
3. home_ownership.py: both paths retain canonical FD/inode and already-held flock probe. Signed update keeps strict exact purpose/generation checks. Receipt-scoped restored construction instead requires no maintenance marker in either root, preserves receipt identity, and loses its exception when ContextVar resets. No environment-only authority or marker removal.
4. native-maintenance workflow: preserve union of both complete pytest lists and add new seam file; native Cargo/probe steps unchanged. Portable workflow auto-merge retains both lists.

New `tests/unit/test_restore_intent_integration.py`: three parametrized cases for clear distinct native HOME / JSON / cleanup blocker, exact receipt identity, fence, context expiry, ordinary refusal and retained staging blockers. Existing signed-update positives/negatives and ordinary dual-root starter matrices remain unchanged. New design034 and architecture integration note describe the boundary.

## Validation — blocked, not passed

Fresh local provenance + focused pytest attempt returned `status=approval_required`, `exit_code=-1`, `pattern_key=tirith:interpreter_hijack_env` for PYTHONPATH with empty output, before shell execution. **Zero fresh behavioral tests or provenance assertions ran.** No rewritten environment/import scheme, installed-package substitute, delegated tests, Cargo substitute, hosted dispatch/rerun, or other approval bypass followed. Automatic PR CI is separate evidence only.

Attempt used disposable HOME/ATC_HOME/TMUX_TMPDIR, explicit checkout src/root PYTHONPATH and supported absolute venv Python; selected new seam, replacement startup gate, universal intent, restored runtime/generation/worker and home ownership suites with --noconftest and asyncio_mode=auto. Tool edit-time syntax checks reported OK; these are not behavioral acceptance. git diff --check clean before staging. Known shell `gh` missing from PATH corrected by using installed /opt/homebrew/bin/gh; no install or environment modification.

## Acceptance / side effects

Keep draft and BLOCK merge/activation acceptance pending authorized execution and independent exact-head review. No main merge, release, key access, cron edits, production restart, real restore or workflow dispatch. Full source-stop→destination ready/faults, native installed/frozen lifecycle, desktop handoff, Settings production invocation and durable activation remain separate unaccepted gates.
