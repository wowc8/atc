# PR384 bundle checkpoint review handoff

DRAFT / NOT READY TO ENABLE INSTALL. Dependency #383 pinned at `04c4ac17ab9d06901b79752451e76f044008bb30`; base remains `sol/packaged-maintenance`. No merge/release/production/key access.

## Follow-up implementation
- Native read-only `acl_get_link_np` / `acl_to_text` binds ACLs, including Darwin's ENOENT empty-ACL result; `listxattr` / `getxattr` with XATTR_NOFOLLOW binds sorted raw attribute names, lengths and SHA256 values (resource forks included). No human-readable xattr output parsing. Reject metadata above 16MiB per node.
- Regular bundle resources stream through a fixed 64KiB SHA256 buffer instead of whole-file allocation; inode/device/length/mode/mtime/ctime consistency checked. Graph retains relative names, node kind, link text, mode, ownership, flags and mtime.
- Added real ACL/xattr preservation and damage tests, mode damage, relative foreign escape/traversal, dangling/self-loop links, no-clobber and a 256MiB sparse resource test. Existing framework facade and roundtrip tests retained.
- Actual Lifecycle/NativeAdapter test now includes a synthetic Mach-O .app signed ad-hoc (`codesign --sign -`), strict deep verification before checkpoint, signed resource mutation, failed candidate readiness, stopped-candidate rollback, restored resource bytes and strict deep verification afterward; retained displaced bundle, checkpoint, journal and review-mode assertions. The test selects its synthetic bundle source through the private test fixture binding before execution. Ad-hoc integrity is NOT Developer ID, notarization or distribution trust.
- Existing install preflight refusal remains unchanged. No download/install invocation enabled.

## Verification and reproducibility
Use PATH beginning `/Users/mcole_studio/AI_Stack/agents/skunkworks/workspace/atc/.venv/bin:/Users/mcole_studio/.cargo/bin:/opt/homebrew/bin`. System Python 3.9 cannot import datetime.UTC; initial wrong-Python test failure is not a product regression.

- Focused graph tests: 2 passed, including 256MiB resource; `evidence/384-focused.log`.
- Actual Lifecycle test: 1 passed covering regular success, regular rollback and signed bundle rollback; `evidence/384-lifecycle.log`.
- Real branch desktop lib.rs compile: cargo check passed with `TAURI_CONFIG='{"bundle":{"externalBin":[]},"build":{"frontendDist":"../frontend"}}'`, isolated target `/tmp/atc-bundle-checkpoint-desktop-target`; `evidence/384-desktop-check.log`. Overrides omit unavailable packaged sidecar and use source frontend directory solely for compile. This is a real Tauri compile, NOT native packaging or production asset acceptance.
- Full native suite final run tracked separately; exact result published in PR comment. Prior full run completed in 41.55 seconds: 46 passed and the newly added fixture failed due to attempted duplicate binding, since corrected and independently green. The parent corruption test `native_adapter::transaction_finish_tests::checkpoint_corruption_refuses_before_first_restore_write` PASSED without changing its fixture/hang behavior. A 30-second timeout was insufficient for the full suite, not proof this test hangs.

## Remaining limitations
Trusted stable same-UID ancestors required: not descriptor-relative protection against hostile concurrent same-user mutation. Creation/access timestamps are not integrity-bound; mtime is. Ownership privilege and broader filesystem/ACL/flags variants require independent review. Large-file test exercises 256MiB and implementation fixes per-file buffering; graph inventory memory remains proportional to node count and metadata is capped per node, not globally. Multi-artifact rollback is not crash-atomic; unresolved intent remains a restart blocker. No Developer ID fixture, native packaging, crash replay, runtime resume or updater enablement claimed.
