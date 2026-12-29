# 055: Retain new Codex tmux creation provenance for the app lifetime

The normal maintenance lifespan installs one provider-neutral `RuntimeCreations`
scope, bound to its existing canonical-home instance ID and backend generation.
Codex obtains socket path, server PID/start time, session ID/creation time, pane ID,
first pane PID and live-pane flag from the same `new-window -P -F` response that
creates the pane. It registers the actual returned handle before the service's
startup handshake. The existing spawn-existing-row API also creates a new runtime;
DB row reconstruction and reconnect do not register anything.

The owner outlives transient RuntimeService and provider instances. Inspection of
an authentic retained handle revalidates the provider tuple using its captured
socket and reports `creation_provenance`. Unknown/reconstructed handles report
`unowned`. Handle target mutation, changed/invalid observations, observation
failure/cancellation, replacement creation under the same session ID, and lifespan
exit invalidate provenance. Ending the scope asserts nothing about runtime exit.
All retained inspection reads, including existence and text, use that captured
socket. Any inspection error (including subprocess startup `OSError`) or
cancellation invalidates only the exact record captured before observation and
propagates to the caller; a concurrent replacement record is preserved. Shared
tmux helpers keep their default-server behavior when no socket is supplied.

This is limited creation provenance, not process ownership or closure authority.
Tmux's formatted tuple is an atomic creation observation; it does not atomically
capture a filesystem socket inode or OS process birth token. PID/start-time reuse,
socket replacement between commands, independent descendants, and helper exits
remain unproved. Creation cancellation or an unusable response can leave an
unregistered pane; this path refuses rather than looking it up and adopting it.
No cleanup, finalizer, quiescence capability, receipt or populated acceptance is
added. Existing fail-closed shutdown inventory policy remains unchanged.

Direct Codex creation and input methods enter the existing process admission
fence, including startup/pending prompt Enter. This closes direct adapter bypass
of that fence without a second admission system. Identity revalidation is an
observation, not an atomic compare-and-input operation. Ordinary reconstructed
handle input retains its existing admission-gated behavior and acquires no new
authority. Session-record inspection, including Ace's later `verify_alive`, now
uses an explicit provider-neutral lookup to resolve an already retained original
with the same unchanged target in the current scope. It passes that original to
the provider for live identity revalidation; it never registers or promotes the
reconstructed handle. Unknown/reconnected sessions, failed/unregistered creations,
superseded targets and ended lifetimes remain unresolved. Other reconstructed
handle operations, including input, retain their prior behavior.

Synthetic tests exercise actual service-to-adapter-to-substrate creation wiring,
inspection through a different RuntimeService, reconstructed/unknown/replaced
handles, every tuple component, failure/cancellation, lifecycle invalidation and
the existing admission fence. No provider or tmux process is launched.
