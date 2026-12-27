# Isolated desktop endpoint routing (PR407)

The recovered routing draft is implemented in this branch, pending independent
review and exact-head disposable native product acceptance. The preserved
fc5413b bundle still uses 8420 and MUST NOT be used for no-8420 acceptance.

`ATC_SERVER_PORT` selects a public IPv4 loopback port (ASCII decimal 1..65535).
Unset desktop selection defaults to 8420. Empty, malformed, out-of-range and
non-Unicode native selections fail closed before backend spawn and before React
mount. No arbitrary URL or owner credentials cross the read-only public-port IPC.
Private Unix-socket authority and generation identity remain unchanged.

Native managed state freezes selection once. Initial command, readiness adapter,
normal replacements and restored destination adapters retain the selection.
Explicit desktop selection overrides restored YAML host/port to loopback. An
unbound adapter's readiness default is NOT an explicit selection: replacement
commands remove inherited port selection and preserve YAML server.port=0 fixtures.
Webview bootstrap awaits IPC before mounting AppContext, whose WebSocket hook
otherwise mounts unconditionally. REST, postBlob, health, WS and terminal share
the endpoint utility; browser proxy and HTTPS/WSS behavior remain supported.

Validation evidence is external at
`../evidence/feedback407-routing-completion-0945.md` and associated logs. Distinguish
full frontend tests/build, source-pinned Python checks, actual desktop compilation
(with externalBin[] compile-only override), standalone native fixtures, and product
acceptance. Author tests are not independent review or packaged-app acceptance.

Before native acceptance: review exact composed head, rebuild exact-head bundle,
then execute authorized disposable native acceptance. Do not launch production,
resume agents, change keys, merge/release, or modify the preserved fc artifact.
