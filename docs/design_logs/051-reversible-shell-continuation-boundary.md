# 051 — Reversible installed-shell continuation boundary (incomplete handoff)

## Decision

The confirmed signed updater must not equate a server transferred into the old
shell with desktop replacement. Add `Lifecycle::execute_with_continuation` and
use it at the real `updater_install_confirmed` call site. Existing `execute`
callers retain their previous behavior. The native-only callback receives the
same retained adapter plus the exact ready candidate generation; it runs before
finish/activation and may not itself commit custody. Any child it starts must be
retained in adapter stop-candidate custody before another fallible operation.

A failed continuation uses the existing owned-candidate cleanup -> checkpoint
rollback -> fresh paused generation -> readiness -> finish sequence. Cleanup
failure blocks rollback; finish failure remains non-rollbackable. The callback
is single-use and is never replayed for the rollback image.

## Bounded result, not delivery

Full shell transfer could not safely be completed in the assigned time. The
production adapter validates purpose/current+1/readiness/replacement custody,
canonical retained lease and intent, then returns the explicit
`installed_shell_continuation_unavailable` error. It does NOT launch a shell.
No second executable probe, signature change, guard enablement, public activation
IPC, recovery-command retry, or old-shell exit was added.

## Exact remaining implementation

Replace that explicit refusal in `normal_replacement.rs::continue_installed_shell`
with a retained installed-shell child and private continuation protocol tied to
the accepted bundle/version and immutable checkpoint/transaction identity.
The NEW shell must enter Tauri startup, own its backend child/private transport,
inherit the canonical lease without an unlock gap, and report shell+backend/UI
readiness. Integrate its custody with `stop_candidate` before fallible work;
only then extend final ownership commit and old-shell awaited exit. The current
`lib.rs` ordinary startup calls `ensure_clear` and creates a fresh backend; it
cannot be reused unchanged while update intent exists. `finish_normal_bound`
currently installs a server child/channel into the OLD shell; it is not this
transfer. Validate crash/partial-transfer/rollback behavior before enabling either
existing guard. No feature-delivered or installed-product claim is made.
