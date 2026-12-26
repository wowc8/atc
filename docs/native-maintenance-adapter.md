# Native maintenance adapter — unavailable security checkpoint

Based on PR371 exact head `9f666bd5bbdb5b8e2f3ef310e41bb3d3962cd760` (dependent on PR369). This is **not a usable native maintenance adapter or end-to-end updater**. No merge, release, installation, restore activation or production runtime launch is authorized by this slice.

## Security correction

Independent review found that an unrelated loopback listener could return plausible discovery/status JSON, receive the native bearer and falsely bind its identities to the owned generation. Client bearer authorization does not authenticate a server. Retaining a child handle and checking UUID equality do not establish listener ownership.

The unsafe path is removed: native startup no longer generates/provisions a capability, explicitly overrides inherited `ATC_MAINTENANCE_TOKEN` with an empty value, and retains only an unavailable adapter. The HTTP writer has **no Authorization header construction**. All authenticated requests and all requests other than public `GET /api/readiness` fail with `maintenance_owned_transport_unavailable` **before connecting**. Discovery remains untrusted data, cannot set the successful fence flag, and cannot authorize drain or mutation. Both identity fields require the full 8-4-4-4-12 hexadecimal UUID structure, not merely a hex/hyphen alphabet.

Public discovery retains a fixed IPv4 loopback endpoint, two-second deadline and 16 KiB cap. A valid UUID does not imply trusted identity. No capability, maintenance mutation or successful generation binding is delivered over HTTP. Normal startup does not fence the backend. No maintenance/install IPC is registered.

## Preserved safeguards

`stop_owned` still refuses with `owned_tree_exit_wait_unavailable`; no maintenance kill is added. Pinned shell-plugin direct-child wait does not prove bounded exit of every descendant/DB user. Normal app Quit behavior is unchanged. Home lease, durable checkpoint, paused startup/readiness, candidate stop, rollback and finish independently refuse. Existing lifecycle tests retain active/unknown and rollback sequencing coverage.

## Validation and remaining delivery gates

The adversarial real-loopback regression returns plausible 200 responses without possessing or inspecting any capability. It failed against the original implementation because Authorization reached the listener, and passes after correction: no Authorization and no successful fence/drain. Additional tests cover preselected/stale local identities, pre-connect refusal even without the authenticated flag, malformed UUIDs in either identity field, response bounds, and optimistic/stale status parser rejection. Production Rust modules are compiled by `tests/native-maintenance`; Python fixtures separately exercise the actual owned backend routes without production resources.

**Still required:** implement and independently review trusted owned-child transport/identity binding before any capability delivery, using inherited local process channels or established authenticated transport libraries; full native/package acceptance; explicit consent/status UI; retained-pane quiescence; bounded whole-tree/DB exit and canonical-home lease transfer; durable journal/crash blockers; paused startup/readiness; checkpoint/rollback; signed artifact/feed/activation acceptance; dependent-stack review. PR369's approval gate is unchanged. Disabling this unsafe path is a protective intermediate result, not completion of the user's end-to-end feature. Do not enable installation or restore activation.
