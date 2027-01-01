"""FastAPI application factory with lifespan management."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

import uvicorn
from fastapi import FastAPI, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from atc import __version__
from atc.api.ws.hub import WsHub
from atc.config import Settings, load_settings
from atc.core.errors import ATCError
from atc.core.events import EventBus
from atc.core.sentry import init_sentry
from atc.state.db import clear_connection_app_state, run_migrations, set_connection_app_state
from atc.terminal.pty_stream import PtyStreamPool

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from atc.core.home_ownership import HomeLease

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Application lifespan — startup and shutdown sequence."""
    settings: Settings = app.state.settings
    db_path = settings.database.path
    # Paused/replacement generations expose UI and owned maintenance
    # transport, but must not consume historical rows as live runtime inputs.
    background_enabled = not (
        getattr(app.state, "replacement_pending", False)
        or getattr(app.state, "agents_paused", False)
    )
    import time as _time

    logger.info("ATC v%s starting up (db=%s)", __version__, db_path)
    app.state.startup_at = _time.monotonic()

    # 1. Run DB migrations
    await run_migrations(db_path)

    # 2. Start event bus
    event_bus = EventBus()
    await event_bus.start()
    app.state.event_bus = event_bus

    # 3. Open a persistent DB connection for the app
    import aiosqlite

    db = await aiosqlite.connect(db_path, timeout=30.0)
    await db.execute("PRAGMA journal_mode=WAL")
    await db.execute("PRAGMA foreign_keys=ON")
    await db.execute("PRAGMA busy_timeout=30000")
    db.row_factory = aiosqlite.Row
    set_connection_app_state(db, app.state)
    app.state.db = db

    # 4. Start WebSocket hub
    ws_hub = WsHub()
    app.state.ws_hub = ws_hub

    # Wire failure log broadcasting
    from atc.core.failure_log import set_ws_hub

    set_ws_hub(ws_hub)

    # Wire app event broadcasting
    from atc.core import app_events as _app_events_mod

    _app_events_mod.set_ws_hub(ws_hub)

    # 4b. Start Tower controller
    from atc.tower.controller import TowerController

    tower_controller = TowerController(db, event_bus, ws_hub=ws_hub)
    app.state.tower_controller = tower_controller

    # 5. Start PTY stream pool and wire to WsHub
    pty_pool = PtyStreamPool(event_bus)
    await pty_pool.start()
    app.state.pty_pool = pty_pool

    from atc.api.ws.terminal import TerminalTransport

    terminal_transport = TerminalTransport(pty_pool, ws_hub)
    event_bus.subscribe("pty_output", terminal_transport.output)

    # Forward terminal input from WebSocket clients to PTY
    async def _on_ws_input(channel: str, data: str) -> None:
        # channel is "terminal:{session_id}"
        session_id = channel.removeprefix("terminal:")
        from atc.core.maintenance import MaintenanceRefused, runtime_admission

        @runtime_admission
        async def deliver() -> None:
            await pty_pool.send_keys(session_id, data)

        try:
            await deliver()
        except MaintenanceRefused:
            logger.info("Terminal input refused by maintenance fence")
        except ValueError:
            logger.debug("No PTY reader for session %s (input dropped)", session_id)

    ws_hub.on_input(_on_ws_input)

    # Forward terminal resize events from WebSocket clients to PTY
    async def _on_ws_resize(channel: str, cols: int, rows: int) -> None:
        session_id = channel.removeprefix("terminal:")
        try:
            await pty_pool.resize_pane(session_id, cols, rows)
        except (ValueError, RuntimeError):
            logger.debug("Resize failed for session %s (cols=%d, rows=%d)", session_id, cols, rows)

    ws_hub.on_resize(_on_ws_resize)

    ws_hub.on_subscribe(terminal_transport.subscribe)

    # Auto-start PTY readers when sessions are created with a tmux pane
    async def _on_session_created(data: dict[str, Any]) -> None:
        session_id = data.get("session_id", "")
        if not session_id:
            return
        # Broadcast new session to the frontend so the Aces panel updates
        # immediately without waiting for the next fetchAll poll.
        from atc.state import db as db_ops

        session = await db_ops.get_session(db, session_id)
        if session:
            await ws_hub.broadcast(
                "state",
                {
                    "session_created": True,
                    "session": {
                        "id": session.id,
                        "project_id": session.project_id,
                        "session_type": session.session_type,
                        "name": session.name,
                        "status": session.status,
                        "task_id": session.task_id,
                        "tmux_session": session.tmux_session,
                        "tmux_pane": session.tmux_pane,
                        "created_at": session.created_at,
                        "updated_at": session.updated_at,
                    },
                },
            )

    async def _on_session_status_changed(data: dict[str, Any]) -> None:
        session_id = data.get("session_id", "")
        new_status = data.get("new_status", "")
        if not session_id:
            return

        # When a session transitions to idle (pane just spawned), start the PTY reader
        if new_status == "idle" and pty_pool.get_reader(session_id) is None:
            from atc.state import db as db_ops

            session = await db_ops.get_session(db, session_id)
            if session and session.tmux_pane:
                logger.info(
                    "Auto-starting PTY reader for session %s (pane %s)",
                    session_id,
                    session.tmux_pane,
                )
                try:
                    await pty_pool.add_session(session_id, session.tmux_pane)
                except Exception as _pty_err:
                    # Pane may have died between spawn and PTY reader start (e.g. claude
                    # binary not found). Log and continue — don't crash the event handler.
                    logger.warning(
                        "PTY reader failed for session %s pane %s: %s",
                        session_id,
                        session.tmux_pane,
                        _pty_err,
                    )

        # Broadcast status changes on the state channel for AppContext
        await ws_hub.broadcast(
            "state",
            {
                "sessions_updated": True,
                "session_id": session_id,
                "new_status": new_status,
            },
        )

    async def _on_session_destroyed(data: dict[str, Any]) -> None:
        session_id = data.get("session_id", "")
        if session_id:
            await pty_pool.remove_session(session_id)
            await ws_hub.broadcast(
                "state",
                {
                    "session_destroyed": True,
                    "session_id": session_id,
                    "project_id": data.get("project_id"),
                    "session_type": data.get("session_type"),
                },
            )

    event_bus.subscribe("session_created", _on_session_created)
    event_bus.subscribe("session_status_changed", _on_session_status_changed)
    event_bus.subscribe("session_destroyed", _on_session_destroyed)

    # 6. Start heartbeat monitor
    from atc.core.heartbeat import HeartbeatMonitor

    hb_cfg = settings.heartbeat
    heartbeat_monitor = HeartbeatMonitor(
        db,
        event_bus,
        ws_hub=ws_hub,
        check_interval=hb_cfg.check_interval_seconds,
        stale_threshold=hb_cfg.stale_threshold_seconds,
    )
    app.state.heartbeat_monitor = heartbeat_monitor

    # Auto-register heartbeat when sessions are created
    async def _on_session_created_hb(data: dict[str, Any]) -> None:
        session_id = data.get("session_id", "")
        if session_id:
            await heartbeat_monitor.register(session_id)

    # Auto-deregister heartbeat when sessions are destroyed (clean shutdown)
    async def _on_session_destroyed_hb(data: dict[str, Any]) -> None:
        session_id = data.get("session_id", "")
        if session_id:
            await heartbeat_monitor.deregister(session_id)

    event_bus.subscribe("session_created", _on_session_created_hb)
    event_bus.subscribe("session_destroyed", _on_session_destroyed_hb)

    # Wire WebSocket heartbeat piggyback
    async def _on_ws_heartbeat(session_id: str) -> None:
        await heartbeat_monitor.handle_heartbeat(session_id)

    ws_hub.on_heartbeat(_on_ws_heartbeat)

    # 6b. Run startup cleanup — remove orphaned sessions and staging dirs
    from atc.core.cleanup import run_startup_cleanup

    try:
        if background_enabled:
            cleanup_totals = await run_startup_cleanup(db)
            logger.info("Startup cleanup: %s", cleanup_totals)
    except Exception:
        logger.exception("Startup cleanup failed — continuing")

    # 6c. Run startup smoke test — validates pane spawn + instruction delivery
    import time as _time

    app.state.startup_at = _time.monotonic()
    from atc.core.health import HealthResult as _HealthResult
    from atc.core.health import run_startup_smoke_test

    try:
        if getattr(app.state, "replacement_pending", False) or getattr(
            app.state, "agents_paused", False
        ):
            health = _HealthResult(
                ok=True,
                message="replacement startup: agent smoke intentionally paused",
                duration_ms=0.0,
            )
        else:
            health = await asyncio.wait_for(run_startup_smoke_test(), timeout=15.0)
    except TimeoutError:
        health = _HealthResult(
            ok=False,
            message="smoke test timed out after 15s",
            duration_ms=15000.0,
        )
    except Exception as _exc:
        health = _HealthResult(ok=False, message=f"smoke test error: {_exc}", duration_ms=0.0)

    app.state.health = health
    if health.ok:
        logger.info("Startup smoke test passed (%.0fms)", health.duration_ms)
    else:
        logger.warning("Startup smoke test failed: %s (%.0fms)", health.message, health.duration_ms)

    # 7. Reconnect sessions that were active at last shutdown
    from atc.session.reconnect import reconnect_all
    from atc.state import db as db_ops

    try:
        results = await asyncio.wait_for(
            reconnect_all(db, event_bus=event_bus)
            if not (
                getattr(app.state, "replacement_pending", False)
                or getattr(app.state, "agents_paused", False)
            )
            else asyncio.sleep(0, result={}),
            timeout=20.0,
        )
        if results:
            ok = sum(1 for v in results.values() if v)
            logger.info("Reconnected %d/%d sessions on startup", ok, len(results))
    except TimeoutError:
        logger.warning("Session reconnection timed out after 20s — continuing startup")
    except Exception:
        logger.exception("Session reconnection failed on startup")

    # 7b. Start PTY readers for all reconnected sessions that have live panes
    # (the event-driven auto-start may have missed sessions that were already idle)
    from atc.session.ace import _pane_is_alive

    try:
        all_sessions = await db_ops.list_active_sessions(db) if background_enabled else []
        for sess in all_sessions:
            if sess.tmux_pane and pty_pool.get_reader(sess.id) is None:
                # Verify the pane is actually alive before attaching a PTY reader.
                # A stale pane ID (e.g. %154 from a previous run) will cause
                # "tmux pipe-pane failed: can't find pane" if we blindly attach.
                if not await _pane_is_alive(sess.tmux_pane):
                    logger.warning(
                        "Skipping PTY reader for session %s — pane %s is dead; "
                        "marking session disconnected",
                        sess.id,
                        sess.tmux_pane,
                    )
                    await db_ops.update_session_status(db, sess.id, "disconnected")
                    continue
                logger.info(
                    "Starting PTY reader for reconnected session %s (pane %s)",
                    sess.id,
                    sess.tmux_pane,
                )
                await pty_pool.add_session(sess.id, sess.tmux_pane)
    except Exception:
        logger.exception("Failed to start PTY readers for reconnected sessions")

    # 8. Restore TowerController state from DB so existing tower sessions
    # survive server restarts without the frontend needing to re-create them.
    from atc.tower.controller import TowerState

    try:
        # include_system=True so the 'Tower Workspace' sentinel project is
        # included — the tower session lives there and would be missed otherwise.
        projects = await db_ops.list_projects(db, include_system=True) if background_enabled else []
        restored = False
        for proj in projects:
            if restored:
                break
            tower_sessions = await db_ops.list_sessions(
                db, project_id=proj.id, session_type="tower"
            )
            for ts in tower_sessions:
                if ts.status not in ("error", "disconnected") and ts.tmux_pane:
                    current_provider = settings.agent_provider.default
                    if ts.provider != current_provider:
                        logger.warning(
                            "Tower session %s provider mismatch on restore "
                            "(session=%s current=%s) — refusing restore",
                            ts.id,
                            ts.provider,
                            current_provider,
                        )
                        await db_ops.update_session_status(db, ts.id, "disconnected")
                        continue
                    # Verify the tmux pane is actually alive — don't restore
                    # state for dead panes (let frontend auto-start instead).
                    if not await _pane_is_alive(ts.tmux_pane):
                        logger.warning(
                            "Tower session %s has dead pane %s — skipping restore",
                            ts.id,
                            ts.tmux_pane,
                        )
                        await db_ops.update_session_status(db, ts.id, "disconnected")
                        continue

                    tower_controller._current_project_id = proj.id
                    tower_controller._current_session_id = ts.id
                    # Also check for a leader session
                    leader = await db_ops.get_leader_by_project(db, proj.id)
                    if leader and leader.session_id:
                        leader_session = await db_ops.get_session(db, leader.session_id)
                        if leader_session and leader_session.status not in (
                            "error",
                            "disconnected",
                        ):
                            # Verify leader pane is alive too
                            if leader_session.tmux_pane and await _pane_is_alive(
                                leader_session.tmux_pane
                            ):
                                tower_controller._leader_session_id = leader.session_id
                                tower_controller._current_goal = leader.goal
                                logger.info(
                                    "Restored leader session=%s goal=%s",
                                    leader.session_id,
                                    leader.goal,
                                )
                            else:
                                logger.warning(
                                    "Leader session %s has dead pane — clearing from leader row",
                                    leader.session_id,
                                )
                                await db.execute(
                                    "UPDATE leaders SET session_id = NULL, status = 'idle',"
                                    " updated_at = datetime('now') WHERE id = ?",
                                    (leader.id,),
                                )
                                await db.commit()
                    # Only restore as MANAGING if there is an active goal;
                    # a live pane with no goal means the Tower is effectively
                    # idle and the frontend should not show an active terminal.
                    if tower_controller._current_goal:
                        tower_controller._state = TowerState.MANAGING
                        logger.info(
                            "Restored TowerController state: MANAGING project=%s session=%s",
                            proj.id,
                            ts.id,
                        )
                    else:
                        tower_controller._state = TowerState.IDLE
                        logger.info(
                            "Restored TowerController state: IDLE (no active goal)"
                            " project=%s session=%s",
                            proj.id,
                            ts.id,
                        )

                    # Start PTY reader for the restored tower pane so the frontend
                    # terminal is populated on load (without this the subscribe handler
                    # throws ValueError: No active reader and returns nothing).
                    try:
                        await pty_pool.add_session(ts.id, ts.tmux_pane)
                        logger.info(
                            "Started PTY reader for restored tower session %s (pane %s)",
                            ts.id,
                            ts.tmux_pane,
                        )
                    except Exception as _pty_err:
                        logger.warning(
                            "Could not start PTY reader for restored tower session %s: %s",
                            ts.id,
                            _pty_err,
                        )

                    restored = True
                    break
    except Exception:
        logger.exception("Failed to restore TowerController state from DB")

    # 8b. Auto-start Tower if no session was restored and state is still idle.
    # Skip if a session was already restored (even as IDLE) — the pane is alive
    # and the frontend will show it correctly. Auto-starting on top of a restored
    # session would spawn a duplicate pane with no project context.
    # Runs in background to avoid blocking the lifespan for 30-60s.
    async def _auto_start_tower() -> None:
        try:
            if not settings.tower.enabled or not settings.tower.auto_start:
                logger.info("Tower auto-start disabled by config")
                return
            if tower_controller._current_session_id:
                logger.info(
                    "Tower has restored session %s — skipping auto-start",
                    tower_controller._current_session_id,
                )
                return

            if tower_controller._state != TowerState.IDLE:
                return

            # Only auto-start if there are user-created projects to work with.
            # On a fresh install there are no projects yet — starting Tower with
            # project_id=None produces a "● Managing" header with no context,
            # which is confusing and blocks first-run UX.
            from atc.state import db as db_ops

            user_projects = await db_ops.list_projects(db, include_system=False)
            if not user_projects:
                logger.info(
                    "Tower idle with no user projects — skipping auto-start "
                    "(first run or cleared DB)"
                )
                return

            logger.info("Tower is idle with no session — auto-starting session")
            await tower_controller.start_session()
            logger.info("Tower auto-started: session=%s", tower_controller._current_session_id)
        except Exception:
            logger.exception("Tower auto-start failed — Tower will start in idle state")

    # 9. Start resource monitor
    from atc.tracking.resources import ResourceMonitor

    resource_monitor = ResourceMonitor(db, event_bus, ws_hub=ws_hub)
    app.state.resource_monitor = resource_monitor

    # 10. Start token trackers
    from atc.tracking.tokens import TokenTracker

    token_cfg = settings.token_tracker
    token_tracker = TokenTracker(
        db,
        event_bus,
        ws_hub=ws_hub,
        poll_interval=token_cfg.poll_interval_seconds,
    )
    app.state.token_tracker = token_tracker

    from atc.providers.codex.usage import CodexUsageSyncService

    codex_usage_sync = CodexUsageSyncService(
        db,
        event_bus,
        ws_hub=ws_hub,
        sessions_glob=token_cfg.codex_sessions_glob,
        poll_interval=token_cfg.poll_interval_seconds,
    )
    app.state.codex_usage_sync = codex_usage_sync

    # 11. Start GitHub tracker
    from atc.tracking.github import GitHubTracker

    github_tracker = GitHubTracker(db, event_bus, ws_hub=ws_hub)
    app.state.github_tracker = github_tracker

    # 13. Start memory consolidation cron
    from atc.memory.cron import MemoryCron

    memory_cron = MemoryCron(db_path, event_bus, ws_hub=ws_hub)
    app.state.memory_cron = memory_cron

    # 14. Start backup service
    from pathlib import Path as _Path

    from atc.backup.service import BackupService

    backup_cfg = settings.backup
    backup_service = BackupService(
        db_path=_Path(db_path),
        config_path=_Path("config.yaml"),
        backup_dir=_Path(backup_cfg.local_backup_dir).expanduser(),
        keep_last_n=backup_cfg.keep_last_n,
    )
    app.state.backup_service = backup_service

    # Log auth mode warning
    from atc.agents.auth import get_auth_mode

    _auth_mode = get_auth_mode()
    if _auth_mode == "oauth":
        _key = (
            os.environ.get("ATC_ANTHROPIC_API_KEY")
            or os.environ.get("ANTHROPIC_API_KEY")
            or os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
        )
        if _key:
            logger.warning(
                "Running in OAuth mode — API-key-only provider features are disabled, "
                "concurrent sessions may conflict. Set ATC_ANTHROPIC_API_KEY "
                "for full functionality."
            )
        else:
            # No env var — using Claude's own stored credentials (best case for local dev)
            logger.info(
                "Auth: Claude Code credentials found at ~/.claude/credentials.json — "
                "agents will run as the logged-in Claude user. "
                "Set ATC_ANTHROPIC_API_KEY for a dedicated API key."
            )
    elif _auth_mode == "api_key":
        logger.info("Auth: API key configured (ATC_ANTHROPIC_API_KEY or ANTHROPIC_API_KEY)")
    elif _auth_mode == "none":
        logger.warning(
            "⚠️  No auth configured. Claude Code does not appear to be logged in "
            "(~/.claude/credentials.json not found) and no API key env vars are set. "
            "Run 'claude login' or set ATC_ANTHROPIC_API_KEY. "
            "Agent terminals will show 'Not logged in' and produce blank terminals."
        )

    # Resolve the claude binary path at startup to handle nvm / non-standard installs.
    # On macOS with nvm, tmux panes spawn without sourcing shell RC files, so the
    # bare "claude" command is not in PATH.  We resolve it once here and update the
    # settings so provider runtime registry lookups pick up the absolute path.
    _resolve_claude_binary(settings)

    from atc.core.background_services import BackgroundServices

    background_services = BackgroundServices(app.state)
    app.state.background_services = background_services
    auto_start_task = None
    try:
        if background_enabled:
            await background_services.authorized_work(ordinary=True)
            auto_start_task = asyncio.create_task(_auto_start_tower())
        logger.info("ATC startup complete")
        yield
    finally:
        logger.info("ATC shutting down")
        if auto_start_task is not None:
            auto_start_task.cancel()
            from contextlib import suppress

            with suppress(asyncio.CancelledError):
                await auto_start_task
        await background_services.stop()
        if getattr(app.state, "ordinary_quit_peer", None) is not None:
            await pty_pool.stop(strict=True)
        else:
            await pty_pool.stop()
        from atc.runtime.tmux.bootstrap import close_owned_bootstraps

        # Ordinary Quit does not authorize terminating even a bootstrap shell's
        # commands. Maintenance retains its existing stricter finalization path.
        if getattr(app.state, "ordinary_quit_peer", None) is None:
            await close_owned_bootstraps()
        await event_bus.stop()
        clear_connection_app_state(db)
        await db.close()


def _resolve_claude_binary(settings: Settings) -> None:
    """Resolve the absolute path to the claude binary and update settings.

    On macOS with nvm, tmux panes spawn without sourcing shell RC files, so the
    bare claude command is often not in PATH.  This function probes common
    install locations at startup and updates settings.agent_provider.claude_command
    to the absolute path so all subsequent spawns find the binary reliably.
    """
    import glob
    import shutil
    from pathlib import Path as _Path

    current_cmd = settings.agent_provider.claude_command
    # If the command contains a space (e.g. "claude --flags"), check just the binary part
    binary_name = current_cmd.split()[0] if current_cmd else "claude"

    # 1. Check if it's already resolvable via PATH
    resolved = shutil.which(binary_name)
    if resolved:
        # Already in PATH — ensure settings uses the full command unchanged
        return

    # 2. Probe common locations
    candidates: list[str] = []
    home = str(_Path.home())
    # nvm installs (sorted so we get the newest node version last → first after reverse)
    candidates.extend(sorted(glob.glob(f"{home}/.nvm/versions/node/*/bin/claude"), reverse=True))
    candidates.append(f"{home}/.npm-global/bin/claude")
    candidates.append("/usr/local/bin/claude")
    candidates.append(f"{home}/.volta/bin/claude")
    candidates.append(f"{home}/.fnm/current/bin/claude")

    for candidate in candidates:
        if _Path(candidate).is_file():
            # Reconstruct the full command with the resolved binary path
            rest = current_cmd[len(binary_name) :].strip()
            new_cmd = candidate if not rest else f"{candidate} {rest}"
            logger.warning(
                "claude binary not found in PATH; resolved to %s — updating settings",
                candidate,
            )
            # Settings is a pydantic model; agent_provider is a nested model.
            # We patch the attribute directly since Settings may be frozen at the top
            # level but agent_provider sub-model fields are mutable.
            try:
                settings.agent_provider.claude_command = new_cmd
            except Exception:
                # If the model is frozen, rebuild agent_provider
                object.__setattr__(
                    settings,
                    "agent_provider",
                    settings.agent_provider.model_copy(update={"claude_command": new_cmd}),
                )
            return

    logger.warning(
        "Could not resolve claude binary from PATH or common locations. "
        "Tmux panes may fail to launch if nvm is not sourced."
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Acquire ownership before configuration or migrations on every server entry."""
    from pathlib import Path

    from atc.backup.review import create_review_app, review_home
    from atc.core.home_ownership import HomeLease, own_app

    home_path = Path(os.environ.get("ATC_HOME", os.getcwd()))
    inherited = os.environ.pop("ATC_REPLACEMENT_LEASE", None)
    if inherited is None:
        home = review_home()
        if home is not None:
            return create_review_app(home)
        lease = HomeLease(home_path)
    else:
        lease = HomeLease.inherited_replacement(
            home_path, int(inherited), int(os.environ["ATC_REPLACEMENT_GENERATION"])
        )
    replacement = lease if inherited is not None else None
    try:
        if review_home(replacement=replacement) is not None:
            raise ValueError("Backend home changed to review mode during startup")
        from atc.backup.local_policy import restored_policy

        policy = restored_policy(lease.home)
        if policy is not None and settings is not None:
            raise ValueError("restore_local_policy_override_refused")
        if settings is None:
            settings = (
                load_settings(lease.home)
                if policy is None
                else load_settings(lease.home, local_policy=policy)
            )
        db_path = Path(settings.database.path)
        db_path = (lease.home / db_path).resolve()
        # A canonical DB directory has exactly one home lease. Containment alone
        # lets ancestor and descendant homes independently admit the same DB,
        # including a writer to an immutable recovery-review database.
        if db_path.parent != lease.home:
            raise ValueError("Database must be directly inside the owned backend home")
        settings = settings.model_copy(deep=True)
        settings.database.path = str(db_path)
        return own_app(_create_app(settings, replacement=replacement), lease, mode="normal")
    except BaseException:
        lease.close()
        raise


def _create_app(
    settings: Settings | None = None, *, replacement: HomeLease | None = None
) -> FastAPI:
    """Create and configure the FastAPI application."""
    from atc.backup.review import create_review_app, review_home

    home = review_home(replacement=replacement)
    if home is not None:
        return create_review_app(home)

    if settings is None:
        settings = load_settings()

    # Initialise Sentry before creating the app so the FastAPI integration hooks in
    init_sentry(settings.sentry)

    app = FastAPI(
        title="ATC",
        version=__version__,
        description="Hierarchical AI orchestration platform",
        lifespan=lifespan,
    )
    app.state.settings = settings

    # Packaged webviews fetch the loopback API cross-origin. Browser dev uses
    # Vite's same-origin proxy, so it does not need additional allowed origins.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["tauri://localhost", "http://tauri.localhost"],
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
        allow_credentials=False,
    )

    # Publish the server's actual address as an environment variable so that
    # agent deploy helpers (deploy.py) and any child processes can discover it
    # dynamically instead of guessing from a hardcoded default.
    import os as _os

    _api_url = f"http://{settings.server.host}:{settings.server.port}"
    _os.environ.setdefault("ATC_API_URL", _api_url)

    # Register domain error handler — serializes ATCError subclasses to JSON
    @app.exception_handler(ATCError)
    async def _atc_error_handler(request: Request, exc: ATCError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.to_dict())

    # Register routers
    from atc.api.routers import (
        aces,
        app_events,
        backup,
        context,
        failure_logs,
        feature_flags,
        heartbeat,
        leader,
        memory,
        orchestration,
        projects,
        qa,
        reconcile,
        system,
        task_graphs,
        tasks,
        tower,
        usage,
    )
    from atc.api.routers import settings as settings_router

    app.include_router(tower.router, prefix="/api/tower", tags=["tower"])
    app.include_router(projects.router, prefix="/api/projects", tags=["projects"])
    app.include_router(tasks.router, prefix="/api", tags=["tasks"])
    app.include_router(task_graphs.router, prefix="/api", tags=["task_graphs"])
    app.include_router(leader.router, prefix="/api", tags=["leader"])
    app.include_router(aces.router, prefix="/api", tags=["aces"])
    app.include_router(app_events.router, prefix="/api", tags=["app_events"])
    app.include_router(usage.router, prefix="/api/usage", tags=["usage"])
    app.include_router(settings_router.router, prefix="/api/settings", tags=["settings"])
    app.include_router(failure_logs.router, prefix="/api", tags=["failure_logs"])
    app.include_router(heartbeat.router, prefix="/api", tags=["heartbeat"])
    app.include_router(feature_flags.router, prefix="/api/feature-flags", tags=["feature_flags"])
    app.include_router(context.router, prefix="/api", tags=["context"])
    app.include_router(memory.router, prefix="/api/memory", tags=["memory"])
    app.include_router(orchestration.router, prefix="/api/orchestration", tags=["orchestration"])
    app.include_router(reconcile.router, prefix="/api/orchestration", tags=["orchestration"])
    app.include_router(backup.router, prefix="/api/backup", tags=["backup"])
    app.include_router(qa.router, prefix="/api/qa", tags=["qa"])
    app.include_router(system.router, prefix="/api/system", tags=["system"])

    @app.get("/api/health")
    async def health(request: Request) -> dict[str, object]:
        import time as _time

        startup_at: float | None = getattr(request.app.state, "startup_at", None)
        startup_duration_ms = (
            (_time.monotonic() - startup_at) * 1000 if startup_at is not None else None
        )
        smoke: object = getattr(request.app.state, "health", None)
        if smoke is None:
            return {
                "status": "ok",
                "message": "startup in progress",
                "duration_ms": 0.0,
                "startup_duration_ms": startup_duration_ms,
                "version": __version__,
            }
        from atc.agents.auth import get_auth_mode
        from atc.core.health import HealthResult

        assert isinstance(smoke, HealthResult)
        return {
            "status": "ok" if smoke.ok else "degraded",
            "message": smoke.message,
            "duration_ms": smoke.duration_ms,
            "startup_duration_ms": startup_duration_ms,
            "version": __version__,
            "auth_mode": get_auth_mode(),
        }

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        hub: WsHub = app.state.ws_hub
        await hub.handle(ws)

    from atc.core.maintenance_lifecycle import install

    return install(app)


def _check_server_port(host: str, port: int) -> None:
    """Match Uvicorn's reuse policy; TIME_WAIT is not a competing owner.

    This is only a diagnostic preflight, not a reservation. The actual server
    bind remains authoritative and still refuses another live listener.
    """
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))


def main() -> None:
    """Entry point for the ATC server."""
    import sys

    if sys.argv[1:2] == ["--startup-reconciliation"]:
        from atc.core.startup_reconciliation import main as startup_recovery

        del sys.argv[1]
        startup_recovery()
        return

    if sys.argv[1:2] == ["--maintenance-restored-candidate"]:
        from atc.backup.restored_runtime import main as restored_worker

        restored_worker()
        return

    if sys.argv[1:2] == ["--maintenance-review-worker"]:
        from atc.core.paused_candidate import main as review_worker

        del sys.argv[1]
        review_worker()
        return

    app = create_app()
    if not hasattr(app.state, "settings"):
        # Review transport uses safe fixed defaults, never restored source settings.
        uvicorn.run(app, host="127.0.0.1", port=8420)
        return

    settings = app.state.settings
    logging.basicConfig(level=getattr(logging, settings.logging.level))

    # Check if port is already in use before starting
    host = settings.server.host
    port = settings.server.port
    try:
        _check_server_port(host, port)
    except OSError as exc:
        logger.error(
            "Cannot bind port %d on %s: %s. "
            "Inspect listener ownership (lsof -i :%d) or choose a different port.",
            port,
            host,
            exc,
            port,
        )
        raise SystemExit(1) from exc

    from atc.core.maintenance_shutdown import run

    run(
        app,
        host=host,
        port=port,
        reload=settings.server.reload,
    )
