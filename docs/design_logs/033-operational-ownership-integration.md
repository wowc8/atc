# 033 — Compose home ownership and owned-channel maintenance

## Status and explicit dependencies

Draft integration on main ad306046db0feebc38b91e306c6b13da6994e724.
Includes **unmerged** PR369 head487a26a7064861444d6003f9f2ba6cbea58f9408 and
PR374 heade43b8e4af6a8736342f6bb5a80430e08c1afa0b8 as author-branch dependencies.
Neither dependency is approved by this integration or merged to main here.

## Decision

Compose the actual normal app factory's ownership wrapper with its existing
maintenance lifespan rather than adding another coordinator. Bind the installed
admission gate to the lease's canonical-home instance and fresh generation before
resources or the private child channel start. Previously these wrappers generated
independent generation UUIDs, so native drain and public readiness did not name
the same owner. Preserve exactly one authoritative admission gate.

Readiness is revoked and this same gate is fenced before channel cancellation and
resource teardown. Keep the home lease until successful complete resource closure;
startup/teardown uncertainty still retains ownership. The real owned-channel tests
now run inside the home lease wrapper, including quiescent/active/unknown,
unsupported, mismatch and timeout provider evidence.

Every HomeLease-backed normal/review startup rejects any unresolved native intent
entry at `<canonical-home>/.atc/maintenance-intent.json`, before configuration,
migrations or runtime startup. Entry type/content is not authority: corrupt files,
directories and dangling links all block without repair. IO uncertainty propagates.
The kernel lease is released after a refusal before resources exist. Marker paths
remain under the existing trusted-directory/same-UID assumptions. Different
ATC_HOME roots are different homes; this is not global exclusion across arbitrary
aliases, hostile filesystem mutation, external DB users or escaped descendants.

## Transaction acceptance not yet met

This integrates production ownership, private-channel drain, startup crash refusal
and orderly shutdown ordering; it does **not** complete usable maintenance.
Native Lifecycle::execute still has no production install/restore invocation.
Native stop must prove all DB users and escaped/external provider processes closed,
then transfer the same canonical lease to native/candidate without a race. Group
absence alone is insufficient. Checkpoint must durably preserve the exact DB and
old payload before mutation; the intent marker is not that checkpoint. Paused
startup, exact candidate-generation readiness, durable ownership handoff and
rollback remain refused by NativeAdapter. Do not enable install/activation from
these integration tests. Built-in retained-provider quiescence remains unknown.

No production restart, release, signing operation, main merge or active-agent
interruption is part of this change.
