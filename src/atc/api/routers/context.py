"""Context entries CRUD REST endpoints.

Routes:
  GET    /api/context                        → list global context entries
  POST   /api/context                        → create global context entry
  GET    /api/projects/{id}/context           → list project context entries
  POST   /api/projects/{id}/context           → create project context entry
  GET    /api/sessions/{id}/context           → list session-scoped entries
  POST   /api/sessions/{id}/context           → create session-scoped entry
  GET    /api/context/{entry_id}              → get single entry (any scope)
  PUT    /api/context/{entry_id}              → update entry
  DELETE /api/context/{entry_id}              → delete entry

Query params (on list endpoints): ?scope=, ?restricted=, ?key=
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from atc.agents.deploy import _DEFAULT_STAGING_ROOT
from atc.api.context_files import SavedContextFiles, read_saved_context_files
from atc.state import db as db_ops

logger = logging.getLogger(__name__)

router = APIRouter()

_VALID_SCOPES = {"global", "project", "tower", "leader", "ace"}


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------


class ContextEntryResponse(BaseModel):
    id: str
    scope: str
    project_id: str | None = None
    session_id: str | None = None
    key: str
    entry_type: str
    value: str
    restricted: bool = False
    position: int = 0
    updated_by: str = ""
    created_at: str = ""
    updated_at: str = ""


class CreateContextEntryRequest(BaseModel):
    key: str
    entry_type: str = "text"
    value: str
    restricted: bool = False
    position: int = 0
    updated_by: str = ""


class CreateSessionContextEntryRequest(BaseModel):
    scope: str  # tower|leader|ace
    key: str
    entry_type: str = "text"
    value: str
    restricted: bool = False
    position: int = 0
    updated_by: str = ""


class UpdateContextEntryRequest(BaseModel):
    value: str | None = None
    entry_type: str | None = None
    position: int | None = None
    restricted: bool | None = None
    updated_by: str | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _get_db(request: Request):  # noqa: ANN202
    return request.app.state.db


def _entry_to_response(entry) -> ContextEntryResponse:  # noqa: ANN001
    return ContextEntryResponse(**entry.__dict__)


def _context_channel(entry) -> str:  # noqa: ANN001
    """Return the WebSocket channel for a context entry's scope."""
    if entry.scope == "global":
        return "context:global"
    if entry.scope == "project" and entry.project_id:
        return f"context:{entry.project_id}"
    if entry.session_id:
        return f"context:session:{entry.session_id}"
    return "context:global"


async def _broadcast_context_change(
    request: Request, action: str, entry,  # noqa: ANN001
) -> None:
    """Broadcast a context change over the WebSocket hub."""
    ws_hub = getattr(request.app.state, "ws_hub", None)
    if ws_hub is None:
        return
    channel = _context_channel(entry)
    payload = {
        "action": action,
        "entry": _entry_to_response(entry).model_dump(),
    }
    await ws_hub.broadcast(channel, payload)


# ---------------------------------------------------------------------------
# Global context endpoints
# ---------------------------------------------------------------------------


@router.get("/context", response_model=list[ContextEntryResponse])
async def list_global_context(
    request: Request,
    restricted: bool | None = Query(None),
    key: str | None = Query(None),
) -> list[ContextEntryResponse]:
    """List all global-scoped context entries."""
    db = await _get_db(request)
    entries = await db_ops.list_context_entries_by_scope(db, "global")
    if restricted is not None:
        entries = [e for e in entries if e.restricted is restricted]
    if key is not None:
        entries = [e for e in entries if e.key == key]
    return [_entry_to_response(e) for e in entries]


@router.post("/context", response_model=ContextEntryResponse, status_code=201)
async def create_global_context(
    body: CreateContextEntryRequest,
    request: Request,
) -> ContextEntryResponse:
    """Create a global-scoped context entry."""
    db = await _get_db(request)
    try:
        entry = await db_ops.create_context_entry(
            db,
            "global",
            body.key,
            body.entry_type,
            body.value,
            restricted=body.restricted,
            position=body.position,
            updated_by=body.updated_by,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except Exception:
        logger.exception("Failed to create global context entry")
        raise HTTPException(status_code=409, detail="Duplicate key") from None
    await _broadcast_context_change(request, "created", entry)
    return _entry_to_response(entry)


# ---------------------------------------------------------------------------
# Project context endpoints
# ---------------------------------------------------------------------------


@router.get("/projects/{project_id}/context-files", response_model=SavedContextFiles)
async def project_context_files(project_id: str, request: Request) -> SavedContextFiles:
    """Read only fixed instruction files at the persisted repository root."""
    db = await _get_db(request)
    project = await db_ops.get_project(db, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    if not project.repo_path:
        return SavedContextFiles(
            status="unavailable", source="repository",
            message="No repository folder is saved for this project.",
        )
    return await asyncio.to_thread(
        read_saved_context_files, Path(project.repo_path), "repository",
    )


@router.get("/sessions/{session_id}/context-files", response_model=SavedContextFiles)
async def session_context_files(session_id: str, request: Request) -> SavedContextFiles:
    """Map saved local identities to the deployment SOT, not arbitrary paths."""
    db = await _get_db(request)
    session = await db_ops.get_session(db, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    unavailable = SavedContextFiles(
        status="unavailable", source="deployment",
        message="No verified local instruction files are available for this session.",
    )
    # Remote sessions must not accidentally expose a similarly named local folder.
    if session.host or session.session_type not in {"tower", "manager", "ace"}:
        return unavailable
    identity = session.id
    if session.session_type == "manager":
        leader = await db_ops.get_leader_by_project(db, session.project_id)
        if leader is None or leader.session_id != session.id:
            return unavailable
        identity = leader.id
    if not identity or Path(identity).name != identity or identity in {".", ".."}:
        return unavailable
    return await asyncio.to_thread(
        read_saved_context_files, _DEFAULT_STAGING_ROOT / identity, "deployment",
        (identity, session.session_type),
    )


@router.get("/projects/{project_id}/context", response_model=list[ContextEntryResponse])
async def list_project_context(
    project_id: str,
    request: Request,
    scope: str | None = Query(None),
    restricted: bool | None = Query(None),
    key: str | None = Query(None),
) -> list[ContextEntryResponse]:
    """List context entries for a project. Defaults to scope='project'."""
    db = await _get_db(request)
    project = await db_ops.get_project(db, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    if scope is not None:
        if scope not in _VALID_SCOPES:
            raise HTTPException(status_code=422, detail=f"Invalid scope: {scope}")
        entries = await db_ops.list_context_entries_by_scope(
            db, scope, project_id=project_id,
        )
    else:
        entries = await db_ops.list_context_entries_by_scope(
            db, "project", project_id=project_id,
        )

    # Auto-seed from leader goal if context is empty — handles sessions that
    # started before context seeding was added, or via CLI paths.
    if not entries and scope in (None, "project"):
        leader = await db_ops.get_leader_by_project(db, project_id)
        if leader and leader.goal:
            seed_pairs = [("goal", "text", leader.goal)]
            if project.description:
                seed_pairs.append(("project_description", "text", project.description))
            if project.repo_path:
                seed_pairs.append(("repo_path", "text", project.repo_path))
            if project.github_repo:
                seed_pairs.append(("github_repo", "text", project.github_repo))
            for seed_key, seed_type, seed_val in seed_pairs:
                try:
                    await db_ops.create_context_entry(
                        db, scope="project", key=seed_key, entry_type=seed_type,
                        value=seed_val, project_id=project_id, updated_by="auto-seed",
                    )
                    await db.commit()
                except Exception:
                    pass
            entries = await db_ops.list_context_entries_by_scope(
                db, "project", project_id=project_id,
            )

    if restricted is not None:
        entries = [e for e in entries if e.restricted is restricted]
    if key is not None:
        entries = [e for e in entries if e.key == key]
    return [_entry_to_response(e) for e in entries]


@router.post(
    "/projects/{project_id}/context",
    response_model=ContextEntryResponse,
    status_code=201,
)
async def create_project_context(
    project_id: str,
    body: CreateContextEntryRequest,
    request: Request,
) -> ContextEntryResponse:
    """Create a project-scoped context entry."""
    db = await _get_db(request)
    project = await db_ops.get_project(db, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    try:
        entry = await db_ops.create_context_entry(
            db,
            "project",
            body.key,
            body.entry_type,
            body.value,
            project_id=project_id,
            restricted=body.restricted,
            position=body.position,
            updated_by=body.updated_by,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except Exception:
        logger.exception("Failed to create project context entry")
        raise HTTPException(status_code=409, detail="Duplicate key") from None
    await _broadcast_context_change(request, "created", entry)
    return _entry_to_response(entry)


# ---------------------------------------------------------------------------
# Session context endpoints (tower / leader / ace)
# ---------------------------------------------------------------------------


@router.get("/sessions/{session_id}/context", response_model=list[ContextEntryResponse])
async def list_session_context(
    session_id: str,
    request: Request,
    scope: str | None = Query(None),
    restricted: bool | None = Query(None),
    key: str | None = Query(None),
) -> list[ContextEntryResponse]:
    """List context entries for a session (tower/leader/ace)."""
    db = await _get_db(request)
    session = await db_ops.get_session(db, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    # Map session_type to context scope
    scope_map = {"tower": "tower", "manager": "leader", "ace": "ace"}
    effective_scope = scope or scope_map.get(session.session_type, session.session_type)

    if effective_scope not in _VALID_SCOPES:
        raise HTTPException(status_code=422, detail=f"Invalid scope: {effective_scope}")

    if scope is None:
        # Default helper behavior should mirror what the agent can actually
        # see: Leaders inherit global + project context plus their own session
        # entries; Aces inherit global + project + parent Leader + own entries.
        # Project-level goal entries shown in the UI must therefore be visible
        # from deployed context_read.sh scripts too.
        parent_session_id = None
        if effective_scope == "ace":
            leader = await db_ops.get_leader_by_project(db, session.project_id)
            parent_session_id = leader.session_id if leader else None
        entries = await db_ops.get_context_for_agent(
            db,
            effective_scope,
            project_id=session.project_id,
            session_id=session_id,
            parent_session_id=parent_session_id,
        )
    else:
        entries = await db_ops.list_context_entries_by_scope(
            db, effective_scope, session_id=session_id,
        )
    if restricted is not None:
        entries = [e for e in entries if e.restricted is restricted]
    if key is not None:
        entries = [e for e in entries if e.key == key]
    return [_entry_to_response(e) for e in entries]


@router.post(
    "/sessions/{session_id}/context",
    response_model=ContextEntryResponse,
    status_code=201,
)
async def create_session_context(
    session_id: str,
    body: CreateSessionContextEntryRequest,
    request: Request,
) -> ContextEntryResponse:
    """Create a session-scoped context entry (tower/leader/ace)."""
    db = await _get_db(request)
    session = await db_ops.get_session(db, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    if body.scope not in ("tower", "leader", "ace"):
        raise HTTPException(
            status_code=422,
            detail=f"Invalid session scope: {body.scope}. Must be tower, leader, or ace.",
        )

    try:
        entry = await db_ops.create_context_entry(
            db,
            body.scope,
            body.key,
            body.entry_type,
            body.value,
            session_id=session_id,
            restricted=body.restricted,
            position=body.position,
            updated_by=body.updated_by,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except Exception:
        logger.exception("Failed to create session context entry")
        raise HTTPException(status_code=409, detail="Duplicate key") from None
    await _broadcast_context_change(request, "created", entry)
    return _entry_to_response(entry)


# ---------------------------------------------------------------------------
# Single-entry endpoints (any scope)
# ---------------------------------------------------------------------------


@router.get("/context/{entry_id}", response_model=ContextEntryResponse)
async def get_context_entry(
    entry_id: str,
    request: Request,
) -> ContextEntryResponse:
    """Get a single context entry by ID."""
    db = await _get_db(request)
    entry = await db_ops.get_context_entry(db, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Context entry not found")
    return _entry_to_response(entry)


@router.put("/context/{entry_id}", response_model=ContextEntryResponse)
async def update_context_entry(
    entry_id: str,
    body: UpdateContextEntryRequest,
    request: Request,
) -> ContextEntryResponse:
    """Update a context entry."""
    db = await _get_db(request)
    updated = await db_ops.update_context_entry(
        db,
        entry_id,
        value=body.value,
        entry_type=body.entry_type,
        position=body.position,
        restricted=body.restricted,
        updated_by=body.updated_by,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Context entry not found")
    await _broadcast_context_change(request, "updated", updated)
    return _entry_to_response(updated)


@router.delete("/context/{entry_id}", status_code=204)
async def delete_context_entry(
    entry_id: str,
    request: Request,
) -> None:
    """Delete a context entry."""
    db = await _get_db(request)
    entry = await db_ops.get_context_entry(db, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Context entry not found")
    await db_ops.delete_context_entry(db, entry_id)
    await _broadcast_context_change(request, "deleted", entry)
