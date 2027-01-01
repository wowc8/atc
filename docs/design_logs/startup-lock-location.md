# Canonical backend lock location compatibility

Backend leases must remain outside the home: opening a review home must not change its contents. Startup, recovery, replacement, restored candidates, native custody, and staged-shell validation must use the same resolver (`atc.core.home_lock` / `owned_transport::home_lock`).

Ordinary writable-parent homes retain `.atc-backend-<name>.lock` beside the home, preserving exclusion with older binaries. Never switch locations in response to an open or flock failure.

For a canonical home owned by the effective uid, an absent legacy lock beneath a root-owned, non-group/other-writable parent that the caller cannot write permits relocation. Older clients cannot create the absent sibling there. Any existing legacy entry (including dangling symlinks) refuses with `backend_legacy_lock_requires_offline_reconciliation`; this patch does not migrate or delete it.

The relocated namespace is the canonical `/var/tmp` directory's `atc-home-leases-<uid>` directory, validated as a non-symlink uid-owned directory with mode 0700. The lock filename is SHA-256 of canonical filesystem path bytes, plus `.lock`; hashing provides stable naming, not cryptographic authorization. No HOME/environment override influences runtime resolution. Validation and recovery never create a registry or lock. Existing regular-file, single-link, descriptor/inode and retained-flock checks remain at the call sites.

Administrative parent permission/ownership changes, or manual removal/replacement of active lock files or the registry, are unsupported. Registry/lock files must not be garbage-collected while owners may exist. Namespace changes require fully offline operator reconciliation, not fallback. This deliberately prioritizes fail-closed compatibility over automatic startup for installations with preexisting protected-parent legacy entries.
