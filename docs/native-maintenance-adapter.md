# Native maintenance owned transport — source integration, not updater completion

Desktop startup creates an exclusive 0700 directory and AF_UNIX listener before
spawning its owned sidecar, passes the private path and native owner generation
in the child environment, and retains the transport in its native adapter.
The normal owned backend lifespan connects once after resource startup, using
Python asyncio's Unix streams and the authoritative admission gate. Teardown
cancels and awaits that channel before resource teardown. Review-mode startup
never installs it. Windows fails closed; this slice supports POSIX desktops.

The filesystem enforces the established local same-UID trust boundary. Other
UIDs cannot traverse the directory; same-UID processes are trusted (this is NOT
protection against malicious code already running as the user's UID). The path
is atomically exclusively created and never adopted. It is not an authenticated
TCP endpoint or proof based on plausible HTTP responses. A same-UID attacker can
already access the user's DB and is outside this model. Native removes only its
own socket/directory on drop. Abrupt shell death may leave an inert directory;
future spawns never reuse it.

No token, bearer, signing material, custom crypto, webview-supplied URL or HTTP
maintenance request is involved. Desktop still clears inherited HTTP capability.
The old `provision` constructor remains a protective denial adapter for legacy
regressions, NOT usable integration. Production uses `provision_owned`.

Frames are newline-delimited bounded JSON: native requests <=1024 bytes,
responses <=16 KiB, absolute two-second native exchange deadline including
accept/write/read. Timeout/IO failure poisons the channel permanently, preventing
late responses from being reused. Backend rejects unknown keys, wrong native
owner, wrong protocol, stale identity and operations outside identity/fence/status,
and never reflects caller strings. Native strictly validates UUID structure and
all conservative fence/status flags. Backend native owner and backend UUID
generation are separate identities. Idle channel lifetime has no idle timeout;
once a request starts it must finish within the backend frame/operation bound.

Disposable Python children exercise the actual production asyncio channel and
admission implementation through the actual Rust adapter, including identity,
fence/status, stale native owner, wrong child owner, timeout and empty stdout/
stderr with a sentinel secret in the child environment. Existing substitute TCP
listener and malformed UUID regressions remain. A synthetic owned-lifespan test
verifies exact shared gate wiring and awaited channel cleanup. Native library
compilation uses a test-only externalBin override; this is not packaged sidecar
or installed native acceptance.

## Remaining gates — no merge/install enablement

The transport can now perform real owned-channel fence/status, but the complete
maintenance/update/restore feature remains INCOMPLETE. Retained panes are unknown,
not idle. `stop_owned` still refuses before unproven whole-tree/DB exit. Exclusive
lease transfer, durable checkpoint/journal/crash recovery, paused startup/readiness,
rollback, signed/package/native acceptance and independent review remain required.
No maintenance/install webview command, agent interruption, automatic resume,
merge, release or installation is enabled. PR369's separate approval gate remains.
