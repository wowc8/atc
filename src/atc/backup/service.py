"""ATC backup service — full-system .atcb archives + legacy project zip exports.

The .atcb format is a gzipped tar archive containing:
  - atc.db         (complete SQLite database, not external/repository files)
  - config.yaml    (optional settings reference, secret-named keys removed)
  - manifest.json  (version, timestamp, SQLite user_version, migration ledger)

config.local.yaml is not included. The database is copied in full and may
contain sensitive data; archives are private files, not encrypted. Configuration
is not automatically applied on restore. See design log 026 for recovery limits.

The legacy ``export_project`` / ``import_project`` functions are preserved for
backwards-compatibility with existing callers.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import shutil
import sqlite3
import tarfile
import tempfile
import uuid
import zipfile
from contextlib import closing, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from atc import __version__
from atc.backup.models import BackupResult, RestoreResult
from atc.core.maintenance import runtime_admission

if TYPE_CHECKING:
    import aiosqlite

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# .atcb format constants
# ---------------------------------------------------------------------------

ATCB_FORMAT_VERSION = 1
_SECRET_SUBSTRINGS = frozenset(["key", "secret", "token", "password"])

# ---------------------------------------------------------------------------
# Legacy .atc-backup.zip constants (preserved for existing tests / callers)
# ---------------------------------------------------------------------------

BACKUP_VERSION = 1
BACKUP_DIR = Path.home() / "Library" / "Application Support" / "com.atc" / "backups"


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _uuid() -> str:
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# .atcb helpers
# ---------------------------------------------------------------------------


def _strip_secrets(data: Any) -> Any:
    """Recursively strip dict keys whose name contains a secret-related word."""
    if isinstance(data, dict):
        return {
            k: _strip_secrets(v)
            for k, v in data.items()
            if not any(s in k.lower() for s in _SECRET_SUBSTRINGS)
        }
    if isinstance(data, list):
        return [_strip_secrets(item) for item in data]
    return data


def _read_database(path: Path) -> sqlite3.Connection:
    """Open an existing SQLite file read-only; never create a missing source."""
    if not path.is_file():
        raise FileNotFoundError(path)
    with path.open("rb") as source:
        if source.read(16) != b"SQLite format 3\x00":
            raise ValueError("Invalid backup database: missing SQLite header")
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def _database_metadata(path: Path) -> tuple[dict[str, int], int, list[str]]:
    with closing(_read_database(path)) as conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Invalid backup database: integrity check failed")
        if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("Invalid backup database: foreign key check failed")
        tables = [
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        ]
        if "projects" not in tables:
            raise ValueError("Invalid backup database: missing projects table")
        counts = {}
        for table in tables:
            quoted = '"' + table.replace('"', '""') + '"'
            counts[table] = int(conn.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0])  # noqa: S608
        user_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        migrations = (
            [
                str(r[0])
                for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")
            ]
            if "schema_migrations" in tables
            else []
        )
        return counts, user_version, migrations


def _snapshot_database(source: Path, target: Path) -> None:
    # Dedicated worker-thread connections: the live ConnectionFactory sets WAL
    # and writes pragmas, which a read-only backup source must not do.
    with closing(_read_database(source)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst, pages=256)
        # A self-contained snapshot must not depend on copied WAL/SHM files.
        dst.execute("PRAGMA journal_mode=DELETE")


_ALLOWED_MEMBERS = frozenset({"atc.db", "config.yaml", "manifest.json"})
_MAX_ARCHIVE_BYTES = 8 * 1024**3
_MAX_METADATA_BYTES = 1024**2


def _unpack_backup(archive: Path, target: Path) -> None:
    """Validate the complete member list, then copy bytes (never extract paths)."""
    try:
        with tarfile.open(archive, "r:gz") as tar:
            members = {}
            total = 0
            for member in tar:
                if (
                    member.name not in _ALLOWED_MEMBERS
                    or not member.isreg()
                    or member.issparse()
                    or member.name in members
                ):
                    raise ValueError(f"Invalid .atcb member: {member.name!r}")
                limit = _MAX_ARCHIVE_BYTES if member.name == "atc.db" else _MAX_METADATA_BYTES
                total += member.size
                if member.size < 0 or member.size > limit or total > _MAX_ARCHIVE_BYTES:
                    raise ValueError("Invalid .atcb: archive size limit exceeded")
                members[member.name] = member
            if "manifest.json" not in members:
                raise ValueError("Invalid .atcb: missing manifest.json")
            manifest_file = tar.extractfile(members["manifest.json"])
            assert manifest_file is not None
            with manifest_file:
                manifest = json.load(manifest_file)
            if not isinstance(manifest, dict):
                raise ValueError("Invalid .atcb: manifest must be an object")
            if (
                type(manifest.get("format_version")) is not int
                or manifest["format_version"] != ATCB_FORMAT_VERSION
            ):
                raise ValueError("Incompatible backup format version")
            if "atc.db" not in members:
                raise ValueError("Invalid .atcb: missing atc.db")
            for name, member in members.items():
                content = tar.extractfile(member)
                assert content is not None
                with content, (target / name).open("xb") as output:
                    shutil.copyfileobj(content, output)
            _database_metadata(target / "atc.db")
    except (
        tarfile.TarError,
        EOFError,
        UnicodeError,
        json.JSONDecodeError,
        sqlite3.DatabaseError,
    ) as exc:
        raise ValueError(f"Invalid .atcb archive: {exc}") from exc


def _guard_restore_target(path: Path) -> None:
    if any(os.path.lexists(str(path) + suffix) for suffix in ("", "-wal", "-shm", "-journal")):
        raise RuntimeError(
            "Refusing to restore over an existing database or SQLite sidecars. "
            "Live restore is disabled; restore only to a new, unused offline path."
        )


# ---------------------------------------------------------------------------
# BackupService
# ---------------------------------------------------------------------------


class BackupService:
    """Creates, restores, and auto-rotates full-system .atcb backups."""

    def __init__(
        self,
        db_path: Path,
        config_path: Path | None = None,
        *,
        backup_dir: Path | None = None,
        keep_last_n: int = 7,
    ) -> None:
        self._db_path = db_path
        self._config_path = config_path or Path("config.yaml")
        self._backup_dir = backup_dir or (Path.home() / "Documents" / "ATC Backups")
        self._keep_last_n = keep_last_n
        self._auto_task: asyncio.Task[None] | None = None

    # ------------------------------------------------------------------
    # create
    # ------------------------------------------------------------------

    @runtime_admission
    async def create(self, output_path: Path | None = None) -> BackupResult:
        """Create a .atcb backup archive.

        If *output_path* is None, writes to the configured backup_dir with a
        timestamp-based filename.
        """
        if output_path is None:
            ts = datetime.now(UTC).strftime("%Y-%m-%d-%H%M%S-%f")
            await asyncio.to_thread(lambda: self._backup_dir.mkdir(parents=True, exist_ok=True))
            output_path = self._backup_dir / f"atc-backup-{ts}-{uuid.uuid4().hex}.atcb"

        if output_path.suffix != ".atcb":
            output_path = output_path.with_suffix(".atcb")

        created_at = _now()
        db_path_str = str(self._db_path)
        config_path = self._config_path
        version = __version__

        def _do_create() -> tuple[int, dict[str, int]]:
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp = Path(tmpdir)
                _snapshot_database(Path(db_path_str), tmp / "atc.db")
                entry_counts, user_version, migrations = _database_metadata(tmp / "atc.db")

                # 3. Copy config.yaml (strip secrets)
                if config_path.exists():
                    with open(config_path) as f:
                        cfg: Any = yaml.safe_load(f) or {}
                    stripped = _strip_secrets(cfg)
                    with open(tmp / "config.yaml", "w") as f:
                        yaml.safe_dump(stripped, f, default_flow_style=False)

                # 4. Write manifest.json
                manifest: dict[str, Any] = {
                    "atc_version": version,
                    "format_version": ATCB_FORMAT_VERSION,
                    "created_at": created_at,
                    "db_schema_version": user_version,
                    "schema_migrations": migrations,
                    "embedding_model": "none",
                    "entry_counts": entry_counts,
                }
                with open(tmp / "manifest.json", "w") as f:
                    json.dump(manifest, f, indent=2)

                files = [tmp / name for name in _ALLOWED_MEMBERS if (tmp / name).exists()]
                if sum(p.stat().st_size for p in files) > _MAX_ARCHIVE_BYTES or any(
                    p.stat().st_size > _MAX_METADATA_BYTES for p in files if p.name != "atc.db"
                ):
                    raise ValueError("Backup exceeds supported archive size limits")

                # Publish a complete, private archive atomically without clobbering
                # an existing explicit destination (including a symlink).
                assert output_path is not None
                output_path.parent.mkdir(parents=True, exist_ok=True)
                fd, staging_name = tempfile.mkstemp(prefix=".atc-backup-", dir=output_path.parent)
                staging = Path(staging_name)
                try:
                    with os.fdopen(fd, "wb") as output:
                        with tarfile.open(fileobj=output, mode="w:gz") as tar:
                            for name in ("atc.db", "config.yaml", "manifest.json"):
                                fp = tmp / name
                                if fp.exists():
                                    tar.add(str(fp), arcname=name)
                        output.flush()
                        os.fsync(output.fileno())
                    os.link(staging, output_path)
                finally:
                    staging.unlink(missing_ok=True)

            size = int(output_path.stat().st_size) if output_path.exists() else 0
            return size, entry_counts

        size_bytes, entry_counts = await asyncio.to_thread(_do_create)

        logger.info(
            "Backup created: %s (%d bytes, projects=%d)",
            output_path,
            size_bytes,
            entry_counts.get("projects", 0),
        )

        return BackupResult(
            path=output_path,
            size_bytes=size_bytes,
            created_at=created_at,
            entry_counts=entry_counts,
        )

    # ------------------------------------------------------------------
    # restore
    # ------------------------------------------------------------------

    async def restore(self, backup_path: Path) -> RestoreResult:
        """Restore exact DB bytes to a NEW offline path only.

        Existing DBs/sidecars are rejected even if apparently closed: we cannot
        prove absence of live readers/writers. The running API disables restore.
        Configuration is reference-only; no migrations or embedding mutations
        are run here. See design log 026 for recovery/portability limitations.
        """
        db_path = self._db_path

        def _do_restore() -> dict[str, int]:
            _guard_restore_target(db_path)
            db_path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".atc-restore-", dir=db_path.parent) as tmpdir:
                tmp = Path(tmpdir)
                _unpack_backup(backup_path, tmp)
                counts, _, _ = _database_metadata(tmp / "atc.db")
                staged = tmp / "atc.db"
                staged.chmod(0o600)
                with staged.open("rb") as source:
                    os.fsync(source.fileno())
                _guard_restore_target(db_path)
                # Atomic no-clobber publication; never replace an existing inode.
                os.link(staged, db_path)
                return counts

        entry_counts = await asyncio.to_thread(_do_restore)
        logger.info("Database restored to new offline path: %s", db_path)
        return RestoreResult(
            projects_count=entry_counts.get("projects", 0),
            sessions_count=entry_counts.get("sessions", 0),
            memories_count=entry_counts.get("tower_memory", 0),
            rebuilt_embeddings=0,
        )

    # ------------------------------------------------------------------
    # Auto-backup
    # ------------------------------------------------------------------

    async def schedule_auto_backup(self, interval_hours: int = 24) -> None:
        """Start background auto-backup loop (idempotent — safe to call twice)."""
        if self._auto_task is not None:
            return
        self._auto_task = asyncio.create_task(
            self._auto_backup_loop(interval_hours),
            name="atc-auto-backup",
        )
        logger.info("Auto-backup scheduled every %dh → %s", interval_hours, self._backup_dir)

    async def stop_auto_backup(self) -> None:
        """Cancel the auto-backup background task."""
        if self._auto_task is not None:
            self._auto_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._auto_task
            self._auto_task = None

    async def _auto_backup_loop(self, interval_hours: int) -> None:
        while True:
            await asyncio.sleep(interval_hours * 3600)
            try:
                result = await self.create()
                logger.info("Auto-backup complete: %s (%d bytes)", result.path, result.size_bytes)
                await asyncio.to_thread(self._prune_old_backups)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Auto-backup failed: %s", exc)

    def _prune_old_backups(self) -> None:
        """Delete oldest .atcb files keeping only the last N."""
        if not self._backup_dir.exists():
            return
        backups = sorted(
            self._backup_dir.glob("atc-backup-*.atcb"),
            key=lambda p: p.stat().st_mtime,
        )
        to_delete = backups[: max(0, len(backups) - self._keep_last_n)]
        for p in to_delete:
            try:
                p.unlink()
                logger.info("Pruned old backup: %s", p)
            except OSError as exc:
                logger.warning("Failed to prune backup %s: %s", p, exc)


# ---------------------------------------------------------------------------
# Legacy export helpers (preserved for existing tests and callers)
# ---------------------------------------------------------------------------


async def _export_table_rows(
    db: aiosqlite.Connection,
    table: str,
    *,
    where: str = "",
    params: tuple[Any, ...] = (),
) -> list[dict[str, Any]]:
    """Fetch all rows from a table as dicts."""
    query = f"SELECT * FROM {table}"  # noqa: S608
    if where:
        query += f" WHERE {where}"
    cursor = await db.execute(query, params)
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def export_project(db: aiosqlite.Connection, project_id: str) -> bytes:
    """Export a single project and all its data into a zip archive (bytes)."""
    cursor = await db.execute("SELECT * FROM projects WHERE id = ?", (project_id,))
    project_row = await cursor.fetchone()
    if project_row is None:
        raise ValueError(f"Project {project_id} not found")

    project = dict(project_row)

    data: dict[str, Any] = {
        "backup_version": BACKUP_VERSION,
        "backup_type": "project",
        "exported_at": _now(),
        "project": project,
    }

    pid = (project_id,)
    data["leaders"] = await _export_table_rows(db, "leaders", where="project_id = ?", params=pid)
    data["sessions"] = await _export_table_rows(db, "sessions", where="project_id = ?", params=pid)
    data["tasks"] = await _export_table_rows(db, "tasks", where="project_id = ?", params=pid)
    data["task_graphs"] = await _export_table_rows(
        db, "task_graphs", where="project_id = ?", params=pid
    )
    data["context_entries"] = await _export_table_rows(
        db, "context_entries", where="project_id = ?", params=pid
    )
    data["project_budgets"] = await _export_table_rows(
        db, "project_budgets", where="project_id = ?", params=pid
    )
    data["notifications"] = await _export_table_rows(
        db, "notifications", where="project_id = ?", params=pid
    )
    data["config"] = await _export_table_rows(db, "config")
    data["tower_memory"] = await _export_table_rows(
        db, "tower_memory", where="project_id = ?", params=pid
    )

    return _create_zip(data)


async def export_all(db: aiosqlite.Connection) -> bytes:
    """Export all projects and global data into a zip archive (bytes)."""
    data: dict[str, Any] = {
        "backup_version": BACKUP_VERSION,
        "backup_type": "all",
        "exported_at": _now(),
    }

    data["projects"] = await _export_table_rows(db, "projects")
    data["leaders"] = await _export_table_rows(db, "leaders")
    data["sessions"] = await _export_table_rows(db, "sessions")
    data["tasks"] = await _export_table_rows(db, "tasks")
    data["task_graphs"] = await _export_table_rows(db, "task_graphs")
    data["context_entries"] = await _export_table_rows(db, "context_entries")
    data["project_budgets"] = await _export_table_rows(db, "project_budgets")
    data["notifications"] = await _export_table_rows(db, "notifications")
    data["config"] = await _export_table_rows(db, "config")
    data["tower_memory"] = await _export_table_rows(db, "tower_memory")

    return _create_zip(data)


def _create_zip(data: dict[str, Any]) -> bytes:
    """Create a zip archive containing backup.json."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("backup.json", json.dumps(data, indent=2))
    return buf.getvalue()


def _parse_zip(raw: bytes) -> dict[str, Any]:
    """Parse a .atc-backup.zip and return the backup data dict."""
    buf = io.BytesIO(raw)
    with zipfile.ZipFile(buf, "r") as zf:
        if "backup.json" not in zf.namelist():
            raise ValueError("Invalid backup: missing backup.json")
        content = zf.read("backup.json")
    data: dict[str, Any] = json.loads(content)
    if data.get("backup_version") != BACKUP_VERSION:
        raise ValueError(f"Unsupported backup version: {data.get('backup_version')}")
    return data


async def _auto_backup_project(db: aiosqlite.Connection, project_id: str) -> Path:
    """Create an auto-backup of an existing project before overwriting."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    backup_bytes = await export_project(db, project_id)
    cursor = await db.execute("SELECT name FROM projects WHERE id = ?", (project_id,))
    row = await cursor.fetchone()
    name = row["name"] if row else "unknown"
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)
    ts = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    path = BACKUP_DIR / f"{safe_name}-{ts}.atc-backup.zip"
    path.write_bytes(backup_bytes)
    logger.info("Auto-backup created: %s", path)
    return path


async def _delete_project_data(db: aiosqlite.Connection, project_id: str) -> None:
    """Delete all data for a project (reverse order of FK dependencies)."""
    pid = (project_id,)
    await db.execute("DELETE FROM context_entries WHERE project_id = ?", pid)
    await db.execute("DELETE FROM task_graphs WHERE project_id = ?", pid)
    await db.execute("DELETE FROM notifications WHERE project_id = ?", pid)
    await db.execute("DELETE FROM project_budgets WHERE project_id = ?", pid)
    await db.execute("DELETE FROM tower_memory WHERE project_id = ?", pid)
    await db.execute("DELETE FROM tasks WHERE project_id = ?", pid)
    await db.execute("DELETE FROM sessions WHERE project_id = ?", pid)
    await db.execute("DELETE FROM leaders WHERE project_id = ?", pid)
    await db.execute("DELETE FROM projects WHERE id = ?", pid)
    await db.commit()


async def _insert_rows(
    db: aiosqlite.Connection,
    table: str,
    rows: list[dict[str, Any]],
) -> None:
    """Insert rows into a table from dicts."""
    if not rows:
        return
    columns = list(rows[0].keys())
    placeholders = ", ".join("?" for _ in columns)
    col_names = ", ".join(columns)
    for row in rows:
        values = [row[c] for c in columns]
        await db.execute(
            f"INSERT OR IGNORE INTO {table} ({col_names}) VALUES ({placeholders})",  # noqa: S608
            values,
        )


async def import_project(
    db: aiosqlite.Connection,
    raw: bytes,
    *,
    target_project_id: str | None = None,
) -> dict[str, Any]:
    """Import a project from a zip archive.

    If target_project_id is given AND exists, auto-backup + replace.
    Otherwise, create a new project with a new ID.
    """
    data = _parse_zip(raw)
    if data.get("backup_type") not in ("project", "all"):
        raise ValueError(f"Unexpected backup type: {data.get('backup_type')}")

    if data["backup_type"] == "all":
        projects = data.get("projects", [])
        if not projects:
            raise ValueError("No projects found in backup")
        project_data = projects[0]
    else:
        project_data = data["project"]

    original_id = project_data["id"]
    auto_backup_path: str | None = None

    if target_project_id:
        cursor = await db.execute("SELECT id FROM projects WHERE id = ?", (target_project_id,))
        existing = await cursor.fetchone()
        if existing:
            backup_path = await _auto_backup_project(db, target_project_id)
            auto_backup_path = str(backup_path)
            await _delete_project_data(db, target_project_id)
            new_id = target_project_id
        else:
            new_id = _uuid()
    else:
        new_id = _uuid()

    project_data["id"] = new_id
    now = _now()
    project_data["created_at"] = now
    project_data["updated_at"] = now

    await _insert_rows(db, "projects", [project_data])

    for table in [
        "leaders",
        "sessions",
        "tasks",
        "task_graphs",
        "context_entries",
        "notifications",
        "tower_memory",
    ]:
        rows = data.get(table, [])
        for row in rows:
            if row.get("project_id") == original_id:
                row["project_id"] = new_id
            if "id" in row:
                row["id"] = _uuid()
        await _insert_rows(db, table, rows)

    for row in data.get("project_budgets", []):
        if row.get("project_id") == original_id:
            row["project_id"] = new_id
    await _insert_rows(db, "project_budgets", data.get("project_budgets", []))

    await db.commit()

    return {
        "project_id": new_id,
        "project_name": project_data.get("name", ""),
        "auto_backup_path": auto_backup_path,
    }


async def import_all(
    db: aiosqlite.Connection,
    raw: bytes,
) -> dict[str, Any]:
    """Import all projects from a full backup."""
    data = _parse_zip(raw)
    if data.get("backup_type") != "all":
        raise ValueError(f"Expected 'all' backup type, got: {data.get('backup_type')}")

    existing_projects = await _export_table_rows(db, "projects")
    auto_backup_paths: list[str] = []
    for proj in existing_projects:
        try:
            path = await _auto_backup_project(db, proj["id"])
            auto_backup_paths.append(str(path))
        except Exception:
            logger.exception("Failed to auto-backup project %s", proj["id"])

    for proj in existing_projects:
        await _delete_project_data(db, proj["id"])

    imported_projects: list[dict[str, str]] = []
    backup_projects = data.get("projects", [])
    id_map: dict[str, str] = {}

    for proj in backup_projects:
        old_id = proj["id"]
        new_id = _uuid()
        id_map[old_id] = new_id
        proj["id"] = new_id
        proj["updated_at"] = _now()
        await _insert_rows(db, "projects", [proj])
        imported_projects.append({"id": new_id, "name": proj.get("name", "")})

    for table in [
        "leaders",
        "sessions",
        "tasks",
        "task_graphs",
        "context_entries",
        "notifications",
        "tower_memory",
    ]:
        rows = data.get(table, [])
        for row in rows:
            old_pid = row.get("project_id", "")
            if old_pid in id_map:
                row["project_id"] = id_map[old_pid]
            if "id" in row:
                row["id"] = _uuid()
        await _insert_rows(db, table, rows)

    for row in data.get("project_budgets", []):
        old_pid = row.get("project_id", "")
        if old_pid in id_map:
            row["project_id"] = id_map[old_pid]
    await _insert_rows(db, "project_budgets", data.get("project_budgets", []))

    await _insert_rows(db, "config", data.get("config", []))

    await db.commit()

    return {
        "imported_projects": imported_projects,
        "auto_backup_paths": auto_backup_paths,
    }
