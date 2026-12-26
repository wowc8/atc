# Operational owned-server shutdown and continuous flock transfer

Draft dependency: PR379 head `79fd7367d0a4c1f21158fc050f7ef15b4e54620e`, pending parent independent review. This branch does not approve or modify PR379.

The existing private owned channel now accepts generation-bound `shutdown` only on a managed Uvicorn server after fencing/drain, a database checkpoint and durable intent exist, and the complete authoritative sessions inventory is EMPTY. Retained runtime identities, including rows without panes, still refuse. No provider exclusion is guessed and no process-group observation is used as writer-closure proof.

The normal CLI and packaged sidecar runner install an actual Uvicorn `should_exit` callback. Uvicorn awaits its existing lifespan; the ownership wrapper runs transfer only after successful original resource and channel finalizers. It sends the existing canonical flock descriptor using SCM_RIGHTS. The receiver holds the SAME open file description, not a newly acquired competing lock. No LOCK_UN, lock-file deletion or reopen occurs; sender close/exit cannot unlock while the receiver or queued descriptor retains it. Failure during closure never emits the descriptor. Intent remains unresolved on both success and crash.

Executed acceptance uses a real disposable Uvicorn child and aiosqlite DB, the production private channel, production ownership/lifespan wrappers, checkpoint, SCM_RIGHTS receipt, competing starter refusal after child exit, and injected resource-finalizer failure with crash-marker refusal. This is not a mock-only contract.

**Remaining exact integration boundary:** `NativeAdapter::stop_owned` still stops after checkpoint with `owned_tree_exit_wait_unavailable`; `OwnedTransport` has no recvmsg/SCM_RIGHTS receiver yet. The Python peer in the process test is the receiving controller. Therefore this draft delivers an operational backend shutdown/continuous-lease transfer implementation, NOT a finished native transaction. Native receiver must validate exactly one descriptor and closure byte, retain it across adapter errors, then connect stop/acquire stages. Native payload checkpoint, paused candidate, rollback and install/restore invocation remain outside this slice. The missing native receiver is unfinished implementation under the author time bound, not an architectural impossibility.

Trusted same-UID/local-filesystem ownership assumptions remain. External uncooperative SQLite users are not excluded by advisory flock. Full desktop packaging and full resource graph acceptance remain untested.
