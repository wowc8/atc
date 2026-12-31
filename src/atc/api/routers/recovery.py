"""Trusted local preparation adapter; only fresh, persistent review homes.

No service shutdown, activation, marker removal, external-file IO or live DB writes.
Approval is artifact binding, not authentication. Same-user trusted filesystem only.
"""

from __future__ import annotations

import asyncio
import fcntl
import json
import os
import sqlite3
import stat
import tarfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from atc.api.routers.backup_inspection import InspectBackupRequest
from atc.backup.portable import approval_document, restore_approved
from atc.backup.review import _inventory, _marker, guard_incomplete
from atc.backup.staging import _sync_dir

if TYPE_CHECKING:
    from collections.abc import Callable

router = APIRouter()
OPERATION = r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"


class PlanRequest(InspectBackupRequest):
    operation_id: str = Field(pattern=OPERATION)
    archive_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    projects: dict[str, str | None]
    roots: list[str]
    root_mappings: list[list[str]] = Field(default_factory=list)


class StageRequest(InspectBackupRequest):
    operation_id: str = Field(pattern=OPERATION)
    destination: str = Field(min_length=1, max_length=4096)
    confirmed: Literal[True]
    document: dict[str, Any]


def _archive(value: str) -> Path:
    path = Path(value)
    if (
        not path.is_absolute()
        or path.resolve(strict=True) != path
        or not stat.S_ISREG(path.lstat().st_mode)
        or path.suffix != ".atcb"
        or path.stat().st_size > 2 * 1024**3
    ):
        raise ValueError("Choose an absolute, symlink-free local .atcb file (at most 2 GiB)")
    return path


def _destination(operation_id: str) -> Path:
    home = Path.home()
    if not home.is_absolute() or home.resolve(strict=True) != home:
        raise ValueError("Recovery parent requires a canonical local HOME")
    destination = home / ".atc-restore-homes" / ("review-" + operation_id)
    active = Path(os.environ.get("ATC_HOME", os.getcwd())).resolve(strict=True)
    if destination == active or destination in active.parents:
        raise ValueError("Cannot stage over the active home")
    return destination


def _plan(body: PlanRequest) -> dict[str, Any]:
    destination = _destination(body.operation_id)
    document = approval_document(
        _archive(body.path),
        {"projects": body.projects, "roots": body.roots, "root_mappings": body.root_mappings},
    )
    if document["approval"]["artifact"]["archive_sha256"] != body.archive_sha256:
        raise ValueError("Archive changed since inspection; inspect again")
    return {
        "version": 1,
        "state": "staging_plan",
        "destination": str(destination),
        "document": _projection(document),
        "activation_allowed": False,
    }


def _projection(document: dict[str, Any]) -> dict[str, Any]:
    """Full binding, without transmitting stored context/config/history."""
    approval = document["approval"]
    return {
        "version": document["version"],
        "request": document["request"],
        "approval": {
            "approval_sha256": approval["approval_sha256"],
            "artifact": {
                key: approval["artifact"][key] for key in ("archive_sha256", "database_sha256")
            },
            "plan": {
                "activation_allowed": False,
                "projects": approval["plan"]["projects"],
                "contexts": [
                    {
                        "reference": {"record_id": item["reference"]["record_id"]},
                        "status": item["status"],
                        "destination": item["destination"],
                    }
                    for item in approval["plan"]["contexts"]
                ],
            },
        },
    }


def _stage(body: StageRequest) -> dict[str, Any]:
    archive = _archive(body.path)
    destination = _destination(body.operation_id)
    if body.destination != str(destination):
        raise ValueError("Destination changed since review; review the plan again")
    # Reinspect all copied bytes/ownership and recompute the exact CLI approval.
    document = approval_document(archive, body.document.get("request"))
    if json.dumps(_projection(document), sort_keys=True) != json.dumps(
        body.document, sort_keys=True
    ):
        raise ValueError("Stale or modified artifact-bound approval")
    parent = destination.parent
    # The namespace is exclusively for never-existing review homes, not active data.
    try:
        parent.mkdir(mode=0o700)
        _sync_dir(parent.parent)
    except FileExistsError:
        pass
    info = parent.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o700
    ):
        raise ValueError("Recovery parent must be an owned private nonsymlink directory")
    fd = os.open(parent / ".owner.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_nlink != 1
        ):
            raise ValueError("Invalid recovery ownership lock")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("Another recovery publication is in progress") from exc
        home = restore_approved(archive, destination, document)
        guard_incomplete(home)
        identity = _marker(home)
        review = _inventory(home)
    finally:
        os.close(fd)
    return {
        "version": 1,
        "home": str(home),
        "state": "paused_review",
        "activation_allowed": False,
        "identity": identity,
        "project_count": len(review["projects"]),
    }


async def _run[Body: BaseModel](
    function: Callable[[Body], dict[str, Any]],
    body: Body,
) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(function, body)
    except (ValueError, OSError, sqlite3.Error, tarfile.TarError) as exc:
        # Recovery failures must never write event logs into the live database.
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/plan")
async def plan_archive(body: PlanRequest) -> dict[str, Any]:
    return await _run(_plan, body)


class ActivationPlanRequest(BaseModel):
    model_config = {"extra": "forbid"}
    operation_id: str = Field(pattern=OPERATION)


class ActivationPrepareRequest(ActivationPlanRequest):
    confirmed: Literal[True]
    document: dict[str, Any]


def _activation_plan(body: ActivationPlanRequest) -> dict[str, Any]:
    from atc.backup.activation import activation_plan

    return activation_plan(_destination(body.operation_id))


def _activation_prepare(body: ActivationPrepareRequest) -> dict[str, Any]:
    from atc.backup.activation import prepare_activation

    return prepare_activation(_destination(body.operation_id), body.document)


@router.post("/activation/plan")
async def plan_activation(body: ActivationPlanRequest) -> dict[str, Any]:
    return await _run(_activation_plan, body)


@router.post("/activation/prepare")
async def reserve_activation(body: ActivationPrepareRequest) -> dict[str, Any]:
    return await _run(_activation_prepare, body)


@router.post("/stage")
async def stage_archive(body: StageRequest) -> dict[str, Any]:
    return await _run(_stage, body)
