"""Tower REST endpoints — goal intake, messaging, progress, and memory.

Routes:
  GET    /api/tower/status           → Tower status summary
  POST   /api/tower/start            → start Tower's own Claude Code session
  POST   /api/tower/stop             → stop Tower's session
  POST   /api/tower/goal             → submit new goal (creates Leader + context)
  POST   /api/tower/message          → send message to Tower's terminal
  GET    /api/tower/progress         → get Leader task graph progress
  GET    /api/tower/memory           → list tower memory entries
  DELETE /api/tower/memory/{key}     → forget a memory entry
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from atc.api.delivery import delivery_response
from atc.tower.controller import TowerBusyError, TowerController

router = APIRouter()


class StartRequest(BaseModel):
    project_id: str | None = None


class GoalRequest(BaseModel):
    project_id: str
    goal: str


class MessageRequest(BaseModel):
    message: str


class TokenReportRequest(BaseModel):
    session_id: str
    input_tokens: int
    output_tokens: int
    model: str


class TowerStatusResponse(BaseModel):
    auto_start_allowed: bool = False
    status: str
    active_projects: int
    total_sessions: int
    state: str
    current_goal: str | None
    current_project_id: str | None
    current_session_id: str | None
    leader_session_id: str | None
    output_line_count: int
    active_ace_count: int
    max_aces: int


class TowerProgressResponse(BaseModel):
    project_id: str | None
    total: int
    done: int
    in_progress: int
    todo: int
    progress_pct: int
    all_done: bool
    task_states: dict[str, int] = Field(default_factory=dict)
    runtime_states: dict[str, int] = Field(default_factory=dict)
    delivery_states: dict[str, int] = Field(default_factory=dict)
    blocked: int = 0
    dispatch_unverified: int = 0


class MemoryEntry(BaseModel):
    id: str
    key: str
    value: str
    project_id: str | None
    created_at: str
    updated_at: str


async def _get_db(request: Request):  # noqa: ANN202
    return request.app.state.db


def _get_tower(request: Request) -> TowerController:
    tower: TowerController | None = getattr(request.app.state, "tower_controller", None)
    if tower is None:
        raise HTTPException(status_code=503, detail="Tower controller not initialized")
    return tower


@router.get("/status", response_model=TowerStatusResponse)
async def tower_status(request: Request) -> TowerStatusResponse:
    """Return a summary of the Tower's current state."""
    db = await _get_db(request)
    tower = _get_tower(request)

    cursor = await db.execute("SELECT COUNT(*) FROM projects WHERE status = 'active'")
    row = await cursor.fetchone()
    active_projects = row[0] if row else 0

    cursor = await db.execute("SELECT COUNT(*) FROM sessions")
    row = await cursor.fetchone()
    total_sessions = row[0] if row else 0

    controller_status = tower.get_status()

    return TowerStatusResponse(
        auto_start_allowed=(
            request.app.state.settings.tower.enabled
            and request.app.state.settings.tower.auto_start
            # Durable recovery/replacement pause overrides automatic startup only.
            # Explicit POST /start remains a user action, not automatic resume.
            and not getattr(request.app.state, "agents_paused", False)
        ),
        status="running",
        active_projects=active_projects,
        total_sessions=total_sessions,
        state=controller_status["state"],
        current_goal=controller_status["current_goal"],
        current_project_id=controller_status["current_project_id"],
        current_session_id=controller_status["current_session_id"],
        leader_session_id=controller_status.get("leader_session_id"),
        output_line_count=controller_status.get("output_line_count", 0),
        active_ace_count=controller_status.get("active_ace_count", 0),
        max_aces=controller_status.get("max_aces", 5),
    )


@router.post("/start")
async def start_tower(body: StartRequest, request: Request) -> dict:
    """Start Tower's own Claude Code session for a project.

    This creates an independent terminal session for Tower, separate
    from the Leader session.
    """
    db = await _get_db(request)
    tower = _get_tower(request)

    # Verify project exists only when a project_id is provided
    if body.project_id is not None:
        cursor = await db.execute("SELECT id FROM projects WHERE id = ?", (body.project_id,))
        row = await cursor.fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"Project {body.project_id} not found")

    try:
        session_id = await tower.start_session(body.project_id)
        services = getattr(request.app.state, "background_services", None)
        if services is not None:
            await services.authorized_work()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    session = await db.execute("SELECT provider FROM sessions WHERE id = ?", (session_id,))
    row = await session.fetchone()
    return {
        "status": "started",
        "session_id": session_id,
        "project_id": body.project_id,
        "provider": row[0] if row else None,
    }


@router.post("/stop")
async def stop_tower(request: Request) -> dict:
    """Stop Tower's Claude Code session and any active Leader."""
    tower = _get_tower(request)
    await tower.stop_session()
    return {"status": "stopped"}


@router.post("/goal")
async def submit_goal(body: GoalRequest, request: Request) -> dict:
    """Submit a new goal for a project's Leader to work on.

    The Tower controller builds a context package, starts the Leader
    session, and begins monitoring progress.
    """
    db = await _get_db(request)
    tower = _get_tower(request)

    # Verify project exists
    cursor = await db.execute("SELECT id FROM projects WHERE id = ?", (body.project_id,))
    row = await cursor.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Project {body.project_id} not found")

    try:
        result = await tower.submit_goal(body.project_id, body.goal)
    except TowerBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return result


@router.post("/message")
async def send_message(body: MessageRequest, request: Request) -> dict[str, object]:
    """Submit a message to Tower's terminal.

    This endpoint can only prove the low-level tmux key submission completed;
    it does not prove the provider read, accepted, or acted on the message.
    """
    tower = _get_tower(request)

    try:
        await tower.send_message(body.message)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=f"Tower pane unavailable: {exc}") from exc

    return delivery_response(
        None,
        fallback_state="submitted",
        message="Message submitted to Tower terminal; provider acknowledgement is not verified",
        recovery="inspect Tower runtime/session status for delivery confirmation",
    )


@router.post("/complete")
async def mark_complete(request: Request) -> dict[str, str]:
    """Mark the current Tower goal as complete."""
    tower = _get_tower(request)
    try:
        await tower.mark_complete()
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"status": "complete"}


@router.get("/progress", response_model=TowerProgressResponse)
async def get_progress(request: Request) -> TowerProgressResponse:
    """Get the current Leader's task graph progress."""
    tower = _get_tower(request)
    progress = await tower.get_progress()
    return TowerProgressResponse(**progress)


@router.post("/tokens")
async def report_tokens(body: TokenReportRequest, request: Request) -> dict[str, str]:
    """Record explicit token usage for a session (primary source over stats-cache).

    Called by ``atc tower tokens <session_id> <input_tokens> <output_tokens> <model>``.
    Fires a ``tokens_reported`` event on the event bus so TokenTracker records it
    and suppresses double-counting from stats-cache polling.
    """
    event_bus = getattr(request.app.state, "event_bus", None)
    if event_bus is None:
        raise HTTPException(status_code=503, detail="Event bus not initialized")

    await event_bus.publish(
        "tokens_reported",
        {
            "session_id": body.session_id,
            "input_tokens": body.input_tokens,
            "output_tokens": body.output_tokens,
            "model": body.model,
        },
    )
    return {"status": "recorded", "session_id": body.session_id}


@router.get("/memory", response_model=list[MemoryEntry])
async def list_memory(request: Request) -> list[MemoryEntry]:
    """List all tower memory entries."""
    db = await _get_db(request)
    cursor = await db.execute("SELECT * FROM tower_memory ORDER BY updated_at DESC")
    rows = await cursor.fetchall()
    return [MemoryEntry(**dict(r)) for r in rows]


@router.delete("/memory/{key}", status_code=204)
async def delete_memory(key: str, request: Request) -> None:
    """Delete a tower memory entry by key."""
    db = await _get_db(request)
    cursor = await db.execute("DELETE FROM tower_memory WHERE key = ?", (key,))
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail=f"Memory key '{key}' not found")
    await db.commit()
