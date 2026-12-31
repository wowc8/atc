# 046 — Explicit durable desktop recovery-store preference

Use the existing native app-data path and private JSON record conventions, rather
than backend config.yaml (unavailable/unsafe during blocked startup) or browser
localStorage (unavailable to Finder/native startup). The shared startup/Settings
form explicitly registers a canonical existing private EMPTY external directory.
Saving is a write-once preference, not recovery consent, selection migration,
ownership inference, lease transfer or agent resume. Its user-home app-data write
is disclosed; the environment-only path remains available for byte-preservation.

The preference binds the desktop anchor and store device/inode. All three native
consumers use one resolver before default-store creation. Invalid persistent state
or an inconsistent environment override fails closed. The command holds the
existing review → maintenance → child lock order, requires an empty child ledger
and no quit, and refuses existing default-store data. No switch/reset/migration UI
is introduced. Existing preparation overlap checks and exclusive offline leases
remain authoritative; configuring a path alone never authorizes preparation.

Component tests cover persistence, no-env resolution, conflicts, identity/media,
permissions, aliases, malformed evidence, consent and non-adoption. Desktop
compilation and mocked mounted UI tests are separate from actual IPC, Finder cold
start, installed pause policy, normal Quit and independent source acceptance.
