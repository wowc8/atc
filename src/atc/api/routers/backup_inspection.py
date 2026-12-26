"""Read-only selection/review bridge; no staging or activation endpoint.

Trusted local files only, using the same exact-schema inspector as the offline CLI.
Source configuration, context contents and runtime identities are never returned.
"""

from __future__ import annotations

import asyncio
import sqlite3
import stat
import tarfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from atc.backup.staging import inspect_staging_archive

router = APIRouter()


class InspectBackupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(min_length=1, max_length=4096)


class ProjectInventory(BaseModel):
    project_id: str
    original_repo_path: str | None


class BackupInventoryResponse(BaseModel):
    version: Literal[1] = 1
    state: Literal["inventory_review"] = "inventory_review"
    archive_sha256: str
    database_sha256: str
    projects: list[ProjectInventory]
    context_count: int
    staging_allowed: Literal[False] = False
    activation_allowed: Literal[False] = False


def _inspect_selection(value: str) -> BackupInventoryResponse:
    path = Path(value)
    if (
        not path.is_absolute()
        or path.resolve(strict=True) != path
        or not stat.S_ISREG(path.lstat().st_mode)
        or path.suffix != ".atcb"
        or path.stat().st_size > 2 * 1024**3
    ):
        raise ValueError("Choose an absolute, symlink-free local .atcb file (at most 2 GiB)")
    artifact = inspect_staging_archive(path)
    return BackupInventoryResponse(
        archive_sha256=artifact.archive_sha256,
        database_sha256=artifact.database_sha256,
        projects=[
            ProjectInventory(project_id=project.project_id, original_repo_path=project.repo_path)
            for project in artifact.inventory.projects
        ],
        context_count=len(artifact.inventory.contexts),
    )


@router.post("/inspect", response_model=BackupInventoryResponse)
async def inspect_backup(body: InspectBackupRequest) -> BackupInventoryResponse:
    """Validate copied archive bytes in private scratch, never the live database."""
    try:
        return await asyncio.to_thread(_inspect_selection, body.path)
    except (ValueError, OSError, sqlite3.Error, tarfile.TarError) as exc:
        # Recovery failures must not write event logs into the live database.
        raise HTTPException(status_code=400, detail=str(exc)) from exc
