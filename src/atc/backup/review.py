"""Persistent, offline-provisioned review-home gate. No activation API exists.

ATC_HOME (or cwd) contains .atc-review.json and a closed, checkpointed atc.db.
The marker is trusted local provisioning input, never restored source config.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sqlite3
import stat
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from atc.core.home_ownership import HomeLease

MARKER = ".atc-review.json"
INCOMPLETE = ".atc-staging-incomplete.json"


def staging_reservation(home: Path) -> Path:
    return home.parent / (".atc-stage-" + home.name + ".json")


def guard_incomplete(home: Path) -> None:
    # Only confirmed absence is safe; predicate helpers suppress I/O errors.
    for path, reason in (
        (
            home / ".atc-activation-pending.json",
            "Restored-home activation transition pending; recovery required",
        ),
        (home / INCOMPLETE, "Incomplete offline staging home; normal startup prohibited"),
        # Parent reservation closes the mkdir -> first-marker crash window.
        (staging_reservation(home), "Incomplete offline staging home; normal startup prohibited"),
    ):
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise ValueError(reason + "; guard I/O uncertain") from exc
        raise ValueError(reason)


def guard_maintenance_intent(home: Path, replacement: HomeLease | None = None) -> None:
    """Consume native crash state without adopting, parsing or clearing it.

    Native uses the user's home, independently of ATC_HOME/cwd. Check both so
    choosing another Python working directory cannot evade that same blocker.
    Only a validated inherited lease can admit its own exact runtime-home marker.
    Environment values and unrelated native-home markers never grant admission.
    """
    for root in (Path.home(), home):
        # Cleanup is never covered by replacement authority, even in its own home.
        for name in ("maintenance-intent.cleanup-pending", "maintenance-intent.json"):
            marker = root / ".atc" / name
            if name == "maintenance-intent.json":
                from atc.backup.restored_runtime import authorized_source

                if authorized_source(root, home):
                    continue
            if (
                name == "maintenance-intent.json"
                and replacement is not None
                and root.resolve() == replacement.home
            ):
                replacement.validate_replacement()
                continue
            try:
                try:
                    marker.lstat()
                except FileNotFoundError:
                    # Missing is clear only if the parent is not a dangling link.
                    try:
                        parent_info = marker.parent.lstat()
                    except FileNotFoundError:
                        continue
                    if stat.S_ISLNK(parent_info.st_mode):
                        marker.parent.stat()
                    continue
            except OSError as exc:
                raise ValueError("maintenance_recovery_required") from exc
            raise ValueError("maintenance_recovery_required")


def review_home(*, replacement: HomeLease | None = None) -> Path | None:
    """Check before settings; explicit homes must exist, including on restart."""
    home = Path(os.environ.get("ATC_HOME", os.getcwd())).absolute()
    from atc.backup.restored_runtime import authorized

    if replacement is not None and home.resolve() != replacement.home:
        raise ValueError("replacement_home_mismatch")
    guard_maintenance_intent(home, replacement)
    if not authorized(home):
        from atc.backup.destination_activation import guard_selection

        guard_selection(home)
        guard_incomplete(home)
    if not home.is_dir():
        raise ValueError("ATC_HOME must be an existing directory")
    marker = home / MARKER
    return home if os.path.lexists(marker) else None


def _marker(home: Path) -> dict[str, Any]:
    path = home / MARKER
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 4096:
        raise ValueError("Invalid review-home marker")
    try:
        data = json.loads(path.read_text())
        if (
            not isinstance(data, dict)
            or set(data) != {"version", "mode", "instance_id", "generation"}
            or type(data["version"]) is not int
            or data["version"] != 1
            or data["mode"] != "review"
        ):
            raise ValueError("Invalid review-home marker")
        for key in ("instance_id", "generation"):
            if not isinstance(data[key], str) or str(UUID(data[key])) != data[key]:
                raise ValueError("Invalid review-home identity")
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid review-home marker") from exc
    return data


def _inventory(home: Path) -> dict[str, Any]:
    """Read a quiescent exact-schema DB without SQLite sidecar writes or migrations."""
    db = home / "atc.db"
    if db.is_symlink() or not db.is_file():
        raise ValueError("Review database must be a regular file")
    if any(os.path.lexists(str(db) + suffix) for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("Review database must be offline and checkpointed")
    policy = json.loads(Path(__file__).with_name("inspection_schema_v1.json").read_text())
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        catalog = conn.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"
        ).fetchall()
        digest = hashlib.sha256(json.dumps(catalog, separators=(",", ":")).encode()).hexdigest()
        if digest != policy["catalog_sha256"]:
            raise ValueError("Unsupported review schema catalog")
        if conn.execute("PRAGMA user_version").fetchone()[0] != policy["user_version"]:
            raise ValueError("Unsupported review user version")
        ledger = [
            r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")
        ]
        if ledger != policy["migrations"]:
            raise ValueError("Unsupported review migration ledger")
        if conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("Invalid review database")
        # quick_check covers structure, not referential integrity. Do not expose
        # a recovery inventory with dangling ownership/history relationships.
        if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("Invalid review database foreign key relationships")
        tables = {
            name: {
                "row_count": conn.execute(
                    'SELECT COUNT(*) FROM "' + name.replace('"', '""') + '"'
                ).fetchone()[0]
            }
            for name in policy["tables"]
        }
        projects = []
        for pid, name, repo in conn.execute("SELECT id,name,repo_path FROM projects ORDER BY id"):
            if not all(isinstance(v, str) for v in (pid, name)) or (
                repo is not None and not isinstance(repo, str)
            ):
                raise ValueError("Invalid review project fields")
            projects.append(
                {
                    "id": pid,
                    "name": name,
                    "repository_availability": "not_checked" if repo else "not_configured",
                }
            )
        context = []
        for cid, scope, kind in conn.execute(
            "SELECT id,scope,entry_type FROM context_entries ORDER BY id"
        ):
            if not all(isinstance(v, str) for v in (cid, scope, kind)):
                raise ValueError("Invalid review context fields")
            context.append(
                {
                    "id": cid,
                    "scope": scope,
                    "entry_type": kind,
                    "availability": "external_not_checked"
                    if kind in ("file", "path")
                    else "stored_in_database",
                }
            )
    return {
        "schema": "supported_exact_schema",
        "tables": tables,
        "projects": projects,
        "context": context,
        "activation_allowed": False,
    }


def create_review_app(home: Path) -> FastAPI:
    from atc.core.home_ownership import HomeLease, own_app

    lease = HomeLease(home)
    try:
        app = _create_review_app(home)
        return own_app(app, lease, mode="review")
    except BaseException:
        lease.close()
        raise


def _create_review_app(home: Path) -> FastAPI:
    """Separate allowlisted app: no normal routers, settings, hub or runtime state."""
    guard_incomplete(home)
    identity = _marker(home)
    boot_id = str(uuid4())
    report: dict[str, Any] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        guard_incomplete(home)
        if _marker(home) != identity:
            raise ValueError("Review marker changed during startup")
        report.update(await asyncio.to_thread(_inventory, home))
        yield

    app = FastAPI(
        title="ATC Recovery Review",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.middleware("http")
    async def restrict(request: Any, call_next: Any) -> Any:
        if request.method != "GET" or request.url.path not in (
            "/",
            "/api/health",
            "/api/review",
            "/api/readiness",
        ):
            return JSONResponse({"detail": "Recovery review mode is read-only"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "mode": "review",
            "instance_id": identity["instance_id"],
            "generation": identity["generation"],
            "boot_id": boot_id,
            "runtime_enabled": False,
        }

    @app.get("/api/health")
    async def get_health() -> dict[str, Any]:
        return health()

    @app.get("/api/review")
    async def get_review() -> dict[str, Any]:
        return {"health": health(), **report}

    @app.get("/", response_class=HTMLResponse)
    async def page() -> str:
        return (
            "<!doctype html><title>ATC Recovery Review</title><h1>Recovery review mode</h1>"
            "<p>Read-only. Agent sessions and runtime services are disabled.</p>"
            "<p>External project and context files have not been checked.</p>"
            '<a href="/api/review">View recovery inventory</a>'
        )

    # No WebSocket routes: Starlette rejects every handshake before acceptance.
    return app
