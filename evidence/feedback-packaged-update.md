# Packaged update cold-start checkpoint

Branch: `sol/packaged-update-acceptance`; reconciled with fetched main `01ca134` (#389, on top of #393). Existing untracked fixture/evidence preserved.

## Baseline failure and explicit cleanup
Original `packaged-update-final/result.json`: real Wry IPC baseline health/private channel and signed prepare passed; confirmed install failed `maintenance_transport_timeout`, generation 1 durable intent retained, replacement frozen server processes 66679/66680 escaped native Quit. This was **not** successful acceptance.

Captured exact executable/cwd/fixture descriptors and journal in local `packaged-update-owned-cleanup.json`. Signalled only proven fixture processes 66680 then 66679; both now absent and 8420 unoccupied. Original `/private/tmp/atc-pu-c23typ91` home and durable intent remain unchanged. Signal cleanup is explicitly not genuine Quit.

## Source correction
Normal replacement used the ordinary 2-second exchange deadline to wait for a cold frozen executable to unpack/import/start. Added a separate spawn-anchored 30-second private startup rendezvous, readiness-driven `poll`, 50ms child-exit/cancellation checks, no frame before peer accept, and no changes to ordinary 2-second framed requests. Startup expiry/cancellation retains listener, exact replacement child, process group and inherited lease; transaction recovery must stop/verify ownership before rollback. Existing identity, native-generation readiness, admission-fence and ledger transfer checks remain authoritative.

Regression adds a real Python ATC backend delayed 3 seconds before import, not a mocked healthy response. Full replacement ownership/error/rollback/Quit cases run alongside it.

## Validation
In progress: native replacement suite and real Wry signed packaged success fixture (actual copied frozen sidecar). Rollback fixture will use the existing generated-only candidate generation-2 refusal and real generation-3 frozen startup. No production gate, feed, release, signer/key rotation or enablement changes.

A compile-time extra identity-generation comparison was removed before execution: backend identity generation is an opaque string, distinct from native generation; existing `native_generation` readiness field remains checked.
