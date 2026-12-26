# 040 — Owned review HTTP and gated confirmed invocation

Native candidate now allocates a loopback ephemeral listener and inherits its exact descriptor alongside the canonical lease and private generation channel. The worker runs the existing restricted review ASGI app through uvicorn, sends private readiness only after server startup, and shuts HTTP/lifespan down before acknowledging stop. Port discovery and plausible foreign HTTP responses cannot authorize candidate readiness.

The selected sibling packaged atc-server accepts --maintenance-review-worker before normal settings/runtime startup. Native setup binds this sibling when present; no webview-controlled executable/path/URL is accepted. Packaged binary execution/signature validation remains an acceptance gate, not a claim supported by source harness tests.

maintenance_confirmed requires explicit confirmation and an allowlisted action, runs on a blocking worker, and calls real Lifecycle.execute through a preflight gate. Begin performs a private owned identity request and then refuses complete_bundle_checkpoint_required before journal, fence, shutdown or mutation. This deliberately does not enable update installation or restored runtime activation. It does not yet open a staged mapped recovery home from the native command; existing offline staging/review remains the path for that operation.

Remaining: complete application bundle and database checkpoint/rollback acceptance; packaged executable trust and PyInstaller descriptor transfer acceptance; native selection of already staged mapped recovery home retaining its existing marker/lease identity; end-to-end Tauri command/permissions/UI acceptance; full crash reconciliation. No runtime resume or old-session replay.
