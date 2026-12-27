# Isolated desktop endpoint: implementation boundary (PR407 / 0937)

**Not implemented/enabled.** Source remains the reviewed fc5413b behavior. Do not
launch the preserved fc5413b native app under a no-8420 authorization: its clients
still connect to 8420. This is missing product routing, not an authorization or
signing blocker. Independent review must follow the completed implementation.

## Concrete complete change required

- `src/atc/config.py:load_settings` currently merges `config.yaml` and
  `config.local.yaml`; there is no existing explicit port environment override.
  `src/atc/api/app.py` takes the resulting server host/port. Introduce a strict
  public loopback-port selection, decimal 1..65535 only, validated before spawn;
  invalid/empty/non-Unicode selection must not fall back. Retain default8420.
  Do not accept arbitrary URLs, forward owner credentials, or change private
  Unix-socket capability/identity transport.
- Freeze selection once in native managed state before setup. Expose only the
  public port through registered read-only IPC. `lib.rs` must bind that port to
  the initial `NativeAdapter` and normal sidecar command. Desktop must explicitly
  pin the backend settings override so restored config cannot redirect clients.
- `native_adapter.rs` stores readiness port separately (default8420).
  `normal_replacement.rs:start_normal` creates another adapter and command;
  propagate selection to BOTH. `restored_candidate.rs:prepare_restored_candidate`
  creates a destination adapter; propagate selection there before its normal
  replacement starts. Verify transfer, rollback and subsequent update preserve it.
- Initialize the webview endpoint before mounting React/AppContext: AppContext
  mounts WS unconditionally, even during blocked startup. Route `utils/api.ts`
  request AND postBlob, `useBackendReady`, `useWebSocket`, and `useTerminal`
  through the same endpoint. No hook may silently fall back while IPC is pending
  or rejected. Browser proxy and HTTPS/WSS behavior must remain supported.

## Regression boundary discovered in bounded draft

Draft archived externally, NOT enabled. Desktop `cargo check --lib` passed with
`TAURI_CONFIG='{"bundle":{"externalBin":[]}}'` (compile-only, no packaged sidecar).
Initial ordinary check refused missing sidecar binary as expected. Full frontend
ran: three readiness/reconnect failures because component-level tests bypass
bootstrap; update fixtures to initialize/mock the real endpoint, not production
fallbacks. New endpoint tests ran; build additionally caught one possibly-undefined
mock call index. Full native suite compiled; Python-backed cases failed because
PATH selected Python without yaml/aiosqlite. Existing native runtime fixtures use
`server.port: 0`; blindly forcing adapter default8420 into replacements would
violate disposable test isolation. Explicitly bind each fixture's actual isolated
port and prove backend command + readiness port + transferred destination agree.
Do not rerun these fixtures with default8420. Existing failed runs did not reach
backend serving; listener8420 recheck was empty.

The available build interpreter has an editable install from another checkout:
Python checks MUST use `PYTHONPATH="$PWD/src"` and assert `atc.config.__file__`
before treating results as current-source evidence. An initial targeted pytest
invocation lacked that pin and imported stale source (9 failed/1 passed); it is
not evidence against the drafted override.

## Next validation gate

Add actual normal/restored spawn-env/readiness regressions and real hook REST,
WS and terminal URL assertions, invalid-selection/no-network checks, pending IPC
startup checks, default and browser regression tests. Run pinned-source Python,
full frontend/typecheck/build, targeted/full native with isolated fixture ports,
and actual desktop manifest compilation. Reserve push/readback time. Only after
independent approval rebuild a new exact-head bundle and perform disposable
native acceptance. The separate exact-fc worktree/app must remain untouched.

No production runtime/data, agents, keys, merge/release or parent ledger changed.
External draft/logs: `evidence/feedback407-routing-0937/` beside worktrees.
