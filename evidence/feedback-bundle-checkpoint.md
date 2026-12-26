# Bundle checkpoint delivery feedback

## Disposition: DRAFT / NOT READY TO ENABLE UPDATER

Explicit dependency: PR #383, pinned parent `04c4ac17ab9d06901b79752451e76f044008bb30` (`sol/packaged-maintenance`). The supplied concatenated `38304c4...` reference was not a SHA; GitHub PR readback established the exact parent above. No main merge/release or production/live-app mutation was performed. No signing/key material was accessed or reconstructed.

## Implemented

- New native-only bundle graph engine (`src-tauri/src/bundle_checkpoint.rs`), integrated into existing payload checkpoint and rollback while preserving regular-file handling.
- Installed bundle is selected using the **existing public** Tauri updater 2.14.1 `extract_path_from_executable` and Tauri `utils::platform::current_exe`; additionally requires exact `.app/Contents/MacOS` layout. No new IPC arbitrary path reader.
- Real directories, single-link regular files and relative internal symlinks are inventoried. Versioned framework `Versions/Current`, facade binary and Resources links are supported, not blanket-rejected. Absolute, dangling, foreign and cyclic links fail closed; special files, hardlinked files and special permission bits refuse.
- Graph binds relative names, kind, exact link text, SHA-256/length, modes, uid/gid, modification timestamps, file flags and extended attributes. `ditto --rsrc --extattr --acl` preserves the graph; postorder no-follow timestamp restoration fixes experimentally demonstrated ditto symlink nanosecond loss. Read-only `codesign --verify --deep --strict` checks source/saved/staged signed bundles; no resigning.
- Existing transaction identity/home/generation/purpose and immutable in-memory serialized manifest bind the entire recovery set. Bundle scope is explicit. Exclusive directory reservations and create-new pending manifest plus hard-link publication prevent clobber; files and directories are synced. Partial evidence remains.
- Saved set is verified immediately after checkpoint and again before rollback. Bundle is fully staged/reverified before config/database restore; `renamex_np(RENAME_SWAP)` exchanges staged/restored bundle and retains displaced candidate. Intent/journal and recovery artifacts are not cleaned up. Multi-artifact commit is not crash atomic; unresolved journal remains the blocker after late errors.

## Verification

Isolated production-module harness target: `/tmp/atc-bundle-checkpoint-target`.

- `cargo test --manifest-path tests/native-maintenance/Cargo.toml payload_checkpoint -- --test-threads=1`: **4 passed** (regular-file preservation, missing config/DB, symlink refusal and retained partial blocker).
- `cargo test --manifest-path tests/native-maintenance/Cargo.toml bundle_checkpoint -- --test-threads=1`: **1 passed**, real synthetic `.app` graph with nested framework links, executable mode, exact whole-graph roundtrip and atomic replacement, retained saved/displaced graphs, no-clobber, corruption detection, absolute/dangling link refusal, unsigned signature rejection.
- Initial compile failed on missing Darwin metadata extension import; corrected. Initial graph roundtrip exposed real symlink timestamp loss in ditto; corrected with no-follow postorder timestamp preservation, not weakened assertions.
- Whole harness was attempted but timed out at 30 seconds during the existing corruption transaction test. Partial log retained in `evidence/feedback-bundle-checkpoint-tests.log`; not a green full-suite claim. Focused tests above ran after final functional changes.

## Outstanding acceptance gaps (do not mistake this for complete enablement)

The eight-minute bounded delivery produced a substantive implementation, **not all requested acceptance**. Existing confirmed-invocation gate is untouched: updater enablement is NOT claimed. This is not a new constant-refusal implementation.

- Positive signed synthetic bundle / actual full Lifecycle bundle rollback with retained journal has not been established; synthetic graph test uses the graph/copy/exchange engine and separately asserts unsigned signature refusal. No fixture was signed and no keys accessed.
- ACLs are copied by ditto but are not yet independently bound in graph integrity metadata. Creation/access timestamps, ownership privilege edge cases and full ACL/flags/xattr fixtures need explicit acceptance coverage.
- Native app compilation for the new Tauri path binding has not been run; public API provenance was checked in installed upstream source, and the isolated harness compiles adapter/checkpoint modules only.
- Requires trusted same-user stable ancestor directories. Graph enumeration and ditto are not descriptor-relative race-proof against a concurrent hostile same-UID writer; no such stronger claim is made.
- No new normal-runtime resume, updater download/install invocation, signing reconstruction, crash replay or release. Complete signed-fixture/metadata/race review and full harness acceptance before replacing PR383's existing confirmed preflight gate.

This draft is intentionally explicit about incompleteness rather than claiming safe updater enablement from focused graph tests alone.
