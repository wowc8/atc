"""Proposal 027 slice 1: archive-only inspection, never restore or activation.

Only private disposable scratch files are written. Callers must treat the report
as sensitive and informational, not as an approval token or a restore plan.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Any

from atc import __version__
from atc.backup.service import _database_metadata, _read_database, _unpack_backup

_REPORT_VERSION = 1
_MAX_REFERENCES = 1000


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _reference_text(value: object, table: str, field: str) -> str:
    # Non-STRICT SQLite TEXT columns can contain BLOBs or NULL identifiers.
    # Never decode/coerce these or leak raw values into diagnostics/reports.
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ValueError(
            f"Invalid backup reference field {table}.{field}: expected nonempty TEXT without NUL"
        )
    return value


def _inspect(archive: Path) -> dict[str, Any]:
    # A fixed reviewed contract, not the destination DB or executed migrations.
    policy = json.loads(Path(__file__).with_name("inspection_schema_v1.json").read_text())
    with tempfile.TemporaryDirectory(prefix=".atc-inspect-") as directory:
        scratch = Path(directory)
        _unpack_backup(archive, scratch)
        counts, user_version, migrations = _database_metadata(scratch / "atc.db")
        manifest = json.loads((scratch / "manifest.json").read_text())
        blockers: list[str] = []
        if user_version != policy["user_version"]:
            blockers.append("unsupported_user_version")
        if migrations != policy["migrations"]:
            blockers.append("unsupported_migration_ledger")
        manifest_counts = manifest.get("entry_counts")
        if (
            manifest.get("db_schema_version") != user_version
            or type(manifest.get("db_schema_version")) is not int
            or manifest.get("schema_migrations") != migrations
            or not isinstance(manifest_counts, dict)
            or any(type(count) is not int for count in manifest_counts.values())
            or manifest_counts != counts
            or not isinstance(manifest.get("atc_version"), str)
            or not manifest["atc_version"]
        ):
            blockers.append("manifest_metadata_mismatch")

        with closing(_read_database(scratch / "atc.db")) as conn:
            conn.execute("PRAGMA query_only=ON")
            conn.execute("PRAGMA trusted_schema=OFF")
            catalog = conn.execute(
                "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"
            ).fetchall()
            digest = hashlib.sha256(json.dumps(catalog, separators=(",", ":")).encode()).hexdigest()
            if digest != policy["catalog_sha256"]:
                blockers.append("unsupported_schema_catalog")
            tables = {}
            for table, count in sorted(counts.items()):
                columns = [r[1] for r in conn.execute(f"PRAGMA table_xinfo({_quote(table)})")]
                expected = policy["tables"].get(table, [])
                tables[table] = {
                    "row_count": count,
                    "columns": columns,
                    "known": table in policy["tables"],
                    "unknown_columns": sorted(set(columns) - set(expected)),
                    "missing_columns": sorted(set(expected) - set(columns)),
                }

            references: list[dict[str, Any]] = []
            total_references = 0

            def add(
                kind: str,
                table: str,
                record_id: object,
                field: str,
                value: object,
                **details: object,
            ) -> None:
                nonlocal total_references
                record_id = _reference_text(record_id, table, "id")
                value = _reference_text(value, table, field)
                details = {key: _reference_text(item, table, key) for key, item in details.items()}
                total_references += 1
                if len(references) < _MAX_REFERENCES:
                    references.append(
                        {
                            "kind": kind,
                            "table": table,
                            "record_id": record_id,
                            "field": field,
                            "value": value,
                            "bundled": False,
                            "availability": "not_checked",
                            **details,
                        }
                    )

            # Never interpret unknown schema objects as trusted path-bearing fields.
            # They remain inventoried and block compatibility, without dropping data.
            if digest == policy["catalog_sha256"]:
                for pid, repo in conn.execute(
                    "SELECT id,repo_path FROM projects WHERE repo_path IS NOT NULL "
                    "AND repo_path != '' ORDER BY id"
                ):
                    add("repository", "projects", pid, "repo_path", repo)
                    for name in ("AGENTS.md", "CLAUDE.md"):
                        add(
                            "instruction_candidate",
                            "projects",
                            pid,
                            "repo_path",
                            repo.rstrip("/") + "/" + name,
                        )
                for cid, scope, entry_type, value in conn.execute(
                    "SELECT id,scope,entry_type,value FROM context_entries "
                    "WHERE entry_type IN ('file','path') ORDER BY id"
                ):
                    add(
                        "context_file",
                        "context_entries",
                        cid,
                        "value",
                        value,
                        scope=scope,
                        entry_type=entry_type,
                    )
                for aid, path in conn.execute(
                    "SELECT id,artifact_path FROM task_assignments "
                    "WHERE artifact_path IS NOT NULL AND artifact_path != '' ORDER BY id"
                ):
                    add("assignment_artifact", "task_assignments", aid, "artifact_path", path)

        return {
            "report_version": _REPORT_VERSION,
            "coverage_policy_version": policy["policy_version"],
            "source_app_version": manifest.get("atc_version"),
            "inspector_app_version": __version__,
            "archive_format_version": manifest["format_version"],
            "db_schema_version": user_version,
            "schema_migrations": migrations,
            "schema_compatibility": {
                "status": "blocked" if blockers else "supported_exact_schema",
                "blockers": blockers,
                "policy": "exact-current-catalog-and-ledger-only",
                "supported_user_version": policy["user_version"],
                "supported_migrations": policy["migrations"],
                "catalog_sha256": digest,
                "missing_tables": sorted(set(policy["tables"]) - set(tables)),
            },
            "activation_allowed": False,
            "activation_blockers": [
                "restore_not_enabled",
                "app_home_generation_not_implemented",
                "persistent_review_mode_not_implemented",
            ],
            "tables": tables,
            "coverage": {
                "policy": "sqlite-all-tables-v1",
                "database": "all_tables_ids_history_and_embedding_bytes_preserved_in_archive",
                "config": (
                    "reference_only_not_applied"
                    if (scratch / "config.yaml").exists()
                    else "not_present"
                ),
                "external_files": "NOT bundled",
                "omissions": [
                    "repositories",
                    "repository AGENTS.md / CLAUDE.md",
                    "external context files and attachments",
                    "deployment instructions",
                    "filesystem transcripts",
                    "provider tools and credentials",
                ],
            },
            "external_references": references,
            "external_reference_inventory": {
                "total_known_references": total_references,
                "truncated": total_references > _MAX_REFERENCES,
                "limit": _MAX_REFERENCES,
                "status": (
                    "known_typed_fields_only"
                    if digest == policy["catalog_sha256"]
                    else "not_interpreted_unsupported_schema"
                ),
                "availability": "not_checked_no_external_filesystem_reads",
                "limitations": "Instruction candidates are not existence claims; arbitrary text, "
                "JSON, config and historical runtime blobs are not path-discovered.",
            },
        }


async def inspect_archive(archive: Path) -> dict[str, Any]:
    """Validate and inventory a v1 .atcb without touching any application instance.

    Malformed archives/reference fields raise ValueError; unsupported schemas return a
    blocked report. Exact schema support is NOT permission to restore/activate.
    No destination, config, provider, migration runner or runtime is consulted.
    """
    return await asyncio.to_thread(_inspect, archive)
