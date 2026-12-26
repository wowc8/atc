# Native maintenance adapter checkpoint

Based on PR371 exact head `9f666bd5bbdb5b8e2f3ef310e41bb3d3962cd760` (dependent on PR369). No updater installation, restore activation, merge, release or runtime launch is authorized by this slice.

## Actual integration

Desktop sidecar startup now provisions a fresh OS-random, per-spawn 256-bit **ephemeral maintenance capability**, sends it only through `ATC_MAINTENANCE_TOKEN`, and retains a private `NativeAdapter` beside the owned child. This is not generation/rotation of updater signing keys. It is not logged, serialized or exposed by an IPC command. Spawn failure cancels ownership reservation; no inherited operator token is reused. Unix is supported; other platforms fail closed pending a platform entropy implementation.

`NativeAdapter` implements the real native `Backend` trait. It discovers the Python instance/generation through `/api/readiness` (whose unqualified response is intentionally 503), then authenticates POST fence and GET status against the actual PR371 wire contract. Discovery alone is not trusted readiness. Authentication proves the backend has the private spawn capability; UUID identity query and response checks bind that process generation to the retained native integer generation. The two generation types are never equated. A replacement listener/stale generation cannot reuse that binding.

Transport uses fixed IPv4 loopback port 8420, no DNS/proxy/redirects or caller-controlled URL, a two-second request deadline and a 16 KiB response cap. Each drain call polls once, not indefinitely. Existing Lifecycle converts active/unknown to terminal refusal with sticky backend fence; no cancellation, agent interruption or implicit unfence occurs. Invalid/auth-failed/oversized/timeout responses fail closed. Normal startup merely provisions the adapter: it does **not** fence the running app. No webview maintenance command was registered, so product consent/error UI integration remains outstanding.

## Deliberate shutdown checkpoint

`stop_owned` refuses with `owned_tree_exit_wait_unavailable`; no maintenance kill is added. Inspected pinned tauri-plugin-shell 2.6.0: `CommandChild::kill(self)` sends group termination and calls `self.inner.wait()` for the direct child. It has no bounded awaited proof for every process-group descendant/DB user; the receiver's Terminated event is also insufficient. It would be unsafe to consume the owned handle and claim all DB users exited. Existing normal-app Quit behavior is unchanged. Implement bounded group/DB exit observation and canonical-home lease transfer before allowing this stage. No synthetic signal-only success is substituted for waiting.

Even `work=idle` therefore cannot reach application/database mutation. Unsupported Backend methods independently deny home-lease acquisition, durable checkpoint, paused startup/readiness, candidate stop, rollback and finish. Existing Unavailable and install permission fences remain unchanged.

## Tests and remaining gates

`tests/native-maintenance` compiles the **actual production Rust modules**, with serde but without Tauri/PyInstaller/frontend dependencies. Loopback fixtures exercise real requests, authentication headers, UUID query binding, stale/malformed/optimistic responses, active/unknown refusal and idle shutdown refusal before the operation closure. `test_native_adapter_contract.py` independently exercises the actual owned FastAPI routes and compares the exact fields the native client consumes for idle/active/retained-pane unknown. No production resources/providers are launched. CI runs both suites, not just path triggers.

Remaining: full desktop library/package compile and real native acceptance; explicit consent/status UI; retained-pane authoritative quiescence (retained panes remain unknown); bounded owned-tree/DB exit and lease transfer; durable journal/crash blockers; restart-paused admission before reconciliation; generation-bound paused readiness; app+DB/schema checkpoint and rollback; signed-artifact/feed/native activation acceptance and independent dependent-stack review. PR369's separate command-approval blocker is not cleared by these tests. PR370 signed release plumbing is not in this PR371-based tree and must be integrated separately. **Do not enable installation.**
