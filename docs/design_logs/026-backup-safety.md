# 026 — SQLite backup safety and fail-closed recovery

## Decision

A `.atcb` is a complete **SQLite database snapshot**, not a complete machine or
project-filesystem backup. Replace checkpoint-plus-raw-copy with SQLite's online
backup API, using dedicated read-only source and private destination connections
in a worker thread. This narrowly scoped exception to `ConnectionFactory` is
necessary: the live factory configures writable WAL connections, whereas snapshot
sources and validation must not create or modify the source database.

Backups require an existing SQLite database with a `projects` table and passing
integrity/foreign-key checks. Missing, empty, corrupt, or relationally inconsistent
databases fail instead of producing apparently successful partial archives.
The snapshot includes committed WAL data, excludes uncommitted transactions, and
is self-contained without copied WAL/SHM files. Counts cover every table, including
unknown future tables. The manifest records SQLite `user_version` (not an invented
ATC schema number) and the migration ledger when present.

Archive names include UTC microseconds and a random identifier. Creation writes a
private staging file, flushes/fsyncs it, and publishes by same-filesystem hard link
without overwriting an existing destination. Failed staging files are removed.
The archive is mode 0600 on POSIX systems; it is **not encrypted or authenticated**.
The database may contain credentials, prompts, paths, and other sensitive data.
`config.local.yaml` is excluded. Optional `config.yaml` is filtered by secret-like
key names, not by a comprehensive secret detector; review it before sharing.

## Coverage: what is and is not portable

Included: the entire SQLite schema and stored rows, including project records,
scoped/global context values, memories and existing embedding bytes, tasks,
sessions, configuration rows, logs, migrations, and unknown tables. No selective
project serialization is used for `.atcb`. Existing legacy project ZIP
import/export remains a separate, narrower workflow and is not hardened here.

**Not included:** repositories, working trees, untracked files, files referenced by
context/path entries, attachments outside SQLite, terminal transcript files,
external tools/models, provider authentication, or running tmux/process state.
A saved file path is preserved as data; its target is neither bundled nor rewritten.
These external files are not modified by backup or restore. Users must preserve
and transfer them separately. An archive alone does not provide a portable,
fully functioning project environment on another machine.

`config.yaml` is reference-only and is not applied on restore. Machine-specific
paths, executables, secrets, and project locations need manual reconciliation.
The service restores exact database bytes and does not run migrations, rebuild
embeddings, recreate sessions, or verify application/runtime compatibility.
`rebuilt_embeddings` is therefore zero. Format version 1 remains supported, but
older archives must satisfy the stricter validation rules. The manifest's ATC
version/migration metadata is diagnostic, not an enforced compatibility gate.
Prefer the originating compatible application version for offline verification;
upgrades/downgrades require a separate reviewed migration plan.

## Restore safety contract

`POST /api/backup/restore` always returns HTTP **409** for a valid request body.
It does not invoke the service, inspect archive paths, write backup logs, replace
an open DB, or claim success. Invalid request bodies can still receive normal
FastAPI validation errors. Coordinated shutdown, writer draining, cache/service
reinitialization, reconnect policy, and restart recovery have **not** been
implemented; a disabled live restore is intentional, not feature completion.

The service-level `BackupService.restore()` is an **offline recovery primitive**:

1. The caller must stop all relevant ATC processes and choose a new, unused DB
   path in a trusted private directory. This is not an API/CLI live-restore path.
2. Any existing target (including symlinks) or `-wal`, `-shm`, or `-journal`
   sidecar causes rejection, even if the database appears closed. No existing
   database is moved, deleted, or overwritten, and no pre-restore raw copy is made.
3. Validate the complete tar member list before copying any member bytes. Only
   top-level regular, non-sparse `manifest.json`, `atc.db`, and optional
   `config.yaml` are allowed. Reject duplicates, traversal/absolute/nested paths,
   symlinks, hard links, directories, devices, FIFOs, invalid manifests/formats,
   missing databases, invalid SQLite data, and failed integrity/foreign-key checks.
   No `extractall()` is used. Metadata is capped at 1 MiB per member and total
   declared unpacked content at 8 GiB. Creation uses the same content limits.
4. Stage in the destination filesystem, validate, set mode 0600, fsync, recheck
   target/sidecars, and publish with a no-clobber hard link. On failure before
   publication no target database is installed. Preserve the original archive and
   original database separately; verify the recovered copy before any startup.

This is not a portable restore wizard. Operators still need a reviewed offline
cutover procedure, external-file transfer/path reconciliation, and compatibility
checks. Do not point a running application at the recovery destination.

## Portability and remaining limits

Hard-link publication requires filesystem support and a writable destination;
unsupported filesystems fail rather than falling back to unsafe overwrite.
POSIX mode bits do not establish equivalent Windows ACL guarantees. Directory
entries are not fsynced, so full power-loss durability is not promised. Target
checks cannot prevent another process from racing to create sidecars; exclusive
offline ownership and a trusted parent directory remain prerequisites. Snapshot
completion under sustained writes is not bounded by an application deadline.

Logical member limits are not a comprehensive hostile-input resource sandbox:
compressed input, decompression CPU, tar metadata parsing, SQLite validation work,
and extension-dependent schemas can still cause resource/compatibility problems.
Use trusted archives; cryptographic provenance/encryption is out of scope.
No Linux/Windows, network-filesystem, power-loss, cloud-upload, production startup,
or cross-version recovery acceptance testing was performed for this patch.

## Verification

Focused `tests/unit/test_backup.py` runs under isolated HOME and explicit
`PYTHONPATH=src`; no production application lifespan is started. The router test
uses a minimal in-process FastAPI app and asserts HTTP 409 without a service call.
Coverage includes legacy ZIP tests, full migrated-schema and stored-row roundtrip
(with project/global context, memory/embedding bytes, task/session/config data and
an unknown table), manifest metadata, WAL with a held reader and uncommitted
writer, concurrent unique names, no-clobber destinations, failed archive cleanup,
invalid/missing databases, unsafe/duplicate members, metadata size limits,
foreign-key violations, existing target/sidecar rejection, POSIX permissions, and
rotation. This is focused regression coverage, not complete integration/e2e or
whole-machine portability certification.
