"""Library-only offline staging. Trusted exclusive parent; never activation/resume.

Synchronous APIs must be called off the application event loop. No source settings
or external paths are read. Approval is a content binding, not authentication.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import stat
import tempfile
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast
from uuid import uuid4

if TYPE_CHECKING:
    from collections.abc import Iterator

from atc.backup.inspection import _inspect
from atc.backup.planning import (
    ContextReference,
    MappingInventory,
    PathPlan,
    ProjectDecision,
    ProjectReference,
    RootMapping,
    plan_paths,
)
from atc.backup.review import INCOMPLETE, MARKER, _inventory, staging_reservation
from atc.backup.service import _unpack_backup


def _json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@dataclass(frozen=True)
class ArtifactInventory:
    archive_sha256: str
    database_sha256: str
    inventory: MappingInventory
    # Exact stored ownership, including NULL project ownership of session contexts.
    stored_ownership: tuple[tuple[str, str | None, str | None], ...]


@dataclass(frozen=True)
class StagingApproval:
    artifact: ArtifactInventory
    decisions: tuple[ProjectDecision, ...]
    chosen_local_roots: tuple[str, ...]
    root_mappings: tuple[RootMapping, ...]
    plan: PathPlan
    approval_sha256: str
    policy_version: int = 1


@contextmanager
def _extracted(archive: Path) -> Iterator[tuple[Path, str]]:
    with tempfile.TemporaryDirectory(prefix=".atc-stage-inspect-") as directory:
        scratch = Path(directory)
        snapshot = scratch / "archive.atcb"
        # Validate precisely these copied bytes, not a second read of caller's path.
        with archive.open("rb") as source, snapshot.open("xb") as target:
            shutil.copyfileobj(source, target)
        digest = _sha(snapshot)
        report = _inspect(snapshot)
        if report["schema_compatibility"]["status"] != "supported_exact_schema":
            raise ValueError("Unsupported staging artifact schema or manifest")
        extracted = scratch / "extracted"
        extracted.mkdir(mode=0o700)
        _unpack_backup(snapshot, extracted)
        _inventory(extracted)  # exact catalog/ledger + structural/relational validation
        yield extracted, digest


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid staging field: " + field)
    return value


def _adapter(extracted: Path, digest: str) -> ArtifactInventory:
    db = extracted / "atc.db"
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        projects = []
        for pid, repo in conn.execute("SELECT id,repo_path FROM projects ORDER BY id"):
            projects.append(
                ProjectReference(
                    _text(pid, "project.id"),
                    None if repo is None else _text(repo, "project.repo_path"),
                )
            )
        project_ids = {p.project_id for p in projects}
        sessions = {}
        for sid, pid in conn.execute("SELECT id,project_id FROM sessions ORDER BY id"):
            sid = _text(sid, "session.id")
            if pid is not None and (not isinstance(pid, str) or pid not in project_ids):
                raise ValueError("Unsupported session ownership")
            sessions[sid] = pid
        contexts = []
        ownership = []
        for cid, scope, kind, value, pid, sid in conn.execute(
            "SELECT id,scope,entry_type,value,project_id,session_id "
            "FROM context_entries ORDER BY id"
        ):
            cid, scope = _text(cid, "context.id"), _text(scope, "context.scope")
            kind, value = _text(kind, "context.type"), _text(value, "context.value")
            ownership.append((cid, pid, sid))
            if scope == "global":
                valid = pid is None and sid is None
            elif scope == "project":
                valid = isinstance(pid, str) and pid in project_ids and sid is None
            elif scope == "session":
                owner = sessions.get(sid) if isinstance(sid, str) else None
                valid = owner is not None and (pid is None or pid == owner)
                pid = owner
            else:
                valid = False
            if not valid:
                raise ValueError("Unsupported context ownership")
            contexts.append(
                ContextReference(
                    cid,
                    cast("Literal['global', 'project', 'session']", scope),
                    kind,
                    value,
                    pid,
                    sid,
                )
            )
    return ArtifactInventory(
        digest,
        _sha(db),
        MappingInventory(tuple(projects), tuple(contexts), complete=True),
        tuple(ownership),
    )


def inspect_staging_archive(archive: Path) -> ArtifactInventory:
    """Full, uncapped, validated artifact-bound typed inventory."""
    with _extracted(archive) as (extracted, digest):
        return _adapter(extracted, digest)


def plan_staging(
    artifact: ArtifactInventory,
    decisions: tuple[ProjectDecision, ...],
    chosen_local_roots: tuple[str, ...],
    root_mappings: tuple[RootMapping, ...] = (),
) -> StagingApproval:
    plan = plan_paths(artifact.inventory, decisions, chosen_local_roots, root_mappings)
    binding = (
        asdict(artifact),
        [asdict(d) for d in decisions],
        chosen_local_roots,
        [asdict(m) for m in root_mappings],
        asdict(plan),
        1,
    )
    return StagingApproval(
        artifact,
        decisions,
        chosen_local_roots,
        root_mappings,
        plan,
        hashlib.sha256(_json(binding)).hexdigest(),
    )


def _sync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _publish(path: Path, data: bytes) -> None:
    # Presence is fail-closed even if interrupted mid-write. No replacement.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    _sync_dir(path.parent)


def _boundary(name: str) -> None:
    """Failure-injection seam; production performs no callbacks or runtime work."""


def stage_new_home(
    archive: Path, approval: StagingApproval, trusted_parent: Path, name: str
) -> Path:
    """Create one private review-only home. On failure leave blockers; no resume.

    Caller guarantees offline exclusive ownership of parent and its ancestors.
    Existing targets (including empty directories/symlinks) are never adopted.
    """
    parent = trusted_parent.absolute()
    if parent.resolve() != parent or parent.is_symlink() or not parent.is_dir():
        raise ValueError("Trusted parent must be a canonical nonsymlink directory")
    info = parent.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o022:
        raise ValueError("Trusted parent must be owned and not group/world writable")
    if not name or name in (".", "..") or Path(name).name != name or "/" in name or "\\" in name:
        raise ValueError("Invalid home name")
    home = parent / name
    if os.path.lexists(home):
        raise FileExistsError(home)
    with _extracted(archive) as (extracted, digest):
        artifact = _adapter(extracted, digest)
        expected = plan_staging(
            artifact, approval.decisions, approval.chosen_local_roots, approval.root_mappings
        )
        if expected != approval:
            raise ValueError("Stale or modified artifact-bound approval")
        reservation = staging_reservation(home)
        _publish(reservation, _json({"approval": approval.approval_sha256}))
        _boundary("reservation")
        home.mkdir(mode=0o700)  # exclusive mkdir, including a racing existing empty home
        _sync_dir(parent)
        _boundary("home_created")
        _publish(home / INCOMPLETE, _json({"version": 1, "approval": approval.approval_sha256}))
        _boundary("incomplete")
        _publish(home / "source.db", (extracted / "atc.db").read_bytes())
        _boundary("source")
        _publish(home / "mapping-audit.json", _json(asdict(approval)))
        _boundary("audit")
        working = extracted / "working.db"
        shutil.copyfile(extracted / "atc.db", working)
        # This is a private disposable offline copy, never a live ConnectionFactory DB.
        with closing(sqlite3.connect(working)) as conn, conn:
            conn.execute("PRAGMA trusted_schema=OFF")
            conn.execute("PRAGMA journal_mode=DELETE")
            for project in approval.plan.projects:
                conn.execute(
                    "UPDATE projects SET repo_path=? WHERE id=?",
                    (project.destination, project.project_id),
                )
            for context in approval.plan.contexts:
                if context.status == "mapped_candidate":
                    conn.execute(
                        "UPDATE context_entries SET value=? WHERE id=?",
                        (json.dumps(context.destination), context.reference.record_id),
                    )
        _boundary("transforms")
        marker = {
            "version": 1,
            "mode": "review",
            "instance_id": str(uuid4()),
            "generation": str(uuid4()),
        }
        _publish(home / MARKER, _json(marker))
        _boundary("review_marker")
        _publish(home / "atc.db", working.read_bytes())
        _boundary("working_database")
        _inventory(home)
        # Bind the completed mapped DB, immutable source, audit and existing identity.
        # Receipt is local trusted provisioning data, not caller authorization.
        _publish(
            home / "activation-receipt.json",
            _json(
                {
                    "version": 1,
                    "files": {
                        name: hashlib.sha256((home / name).read_bytes()).hexdigest()
                        for name in ("source.db", "atc.db", "mapping-audit.json", MARKER)
                    },
                }
            ),
        )
        (home / INCOMPLETE).unlink()
        _sync_dir(home)
        _boundary("incomplete_removed")
        reservation.unlink()
        _sync_dir(parent)
        _boundary("complete")
    return home
