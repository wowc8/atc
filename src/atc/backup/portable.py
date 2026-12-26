"""Operator CLI over artifact-bound offline staging; no second restore engine."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from atc.backup.planning import ProjectDecision, RootMapping
from atc.backup.staging import (
    StagingApproval,
    inspect_staging_archive,
    plan_staging,
    stage_new_home,
)


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key: " + key)
        result[key] = value
    return result


def _load(path: Path) -> Any:
    return json.loads(path.read_text(), object_pairs_hook=_object)


def _decisions(data: Any) -> tuple[ProjectDecision, ...]:
    if not isinstance(data, dict) or not all(
        isinstance(key, str) and (value is None or isinstance(value, str))
        for key, value in data.items()
    ):
        raise ValueError("Projects must be an object of project ID to absolute path or null")
    return tuple(
        ProjectDecision(key, "detach" if value is None else "map", value)
        for key, value in sorted(data.items())
    )


def _approval(archive: Path, request: Any) -> StagingApproval:
    if (
        not isinstance(request, dict)
        or set(request) != {"projects", "roots", "root_mappings"}
        or not isinstance(request["roots"], list)
        or not all(isinstance(root, str) for root in request["roots"])
        or not isinstance(request["root_mappings"], list)
        or not all(
            isinstance(pair, list) and len(pair) == 2 and all(isinstance(v, str) for v in pair)
            for pair in request["root_mappings"]
        )
    ):
        raise ValueError("Invalid approval request")
    return plan_staging(
        inspect_staging_archive(archive),
        _decisions(request["projects"]),
        tuple(request["roots"]),
        tuple(RootMapping(*pair) for pair in request["root_mappings"]),
    )


def approval_document(archive: Path, request: Any) -> dict[str, Any]:
    """JSON-safe plan for operator review; this is a binding, not authentication."""
    approved = _approval(archive, request)
    return json.loads(json.dumps({"version": 1, "request": request, "approval": asdict(approved)}))  # type: ignore[no-any-return]


def restore_approved(archive: Path, destination: Path, document: Any) -> Path:
    """Recompute the full binding, then delegate all publication to staging."""
    if (
        not isinstance(document, dict)
        or set(document) != {"version", "request", "approval"}
        or type(document["version"]) is not int
        or document["version"] != 1
    ):
        raise ValueError("Invalid approval document")
    approved = _approval(archive, document["request"])
    expected = json.loads(json.dumps(asdict(approved)))
    # Canonical JSON distinguishes bool/int and int/float unlike Python equality.
    if json.dumps(expected, sort_keys=True) != json.dumps(document["approval"], sort_keys=True):
        raise ValueError("Stale or modified artifact-bound approval")
    if (
        not destination.is_absolute()
        or destination.parent.resolve(strict=True) != destination.parent
    ):
        raise ValueError("Destination requires an absolute canonical existing parent")
    return stage_new_home(archive, approved, destination.parent, destination.name)


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline new-home recovery; never activation")
    commands = parser.add_subparsers(dest="command", required=True)
    inventory = commands.add_parser("inventory", help="Complete validated artifact inventory")
    inventory.add_argument("archive", type=Path)
    plan = commands.add_parser("plan", help="Emit artifact-bound approval for explicit review")
    plan.add_argument("archive", type=Path)
    plan.add_argument("--projects", type=Path, required=True)
    plan.add_argument("--root", action="append", default=[], help="Chosen local root (repeatable)")
    plan.add_argument("--map-root", nargs=2, action="append", default=[], metavar=("OLD", "NEW"))
    restore = commands.add_parser(
        "restore", help="Stage exactly the approved artifact in a new home"
    )
    restore.add_argument("archive", type=Path)
    restore.add_argument("--destination", type=Path, required=True)
    restore.add_argument("--approval", type=Path, required=True)
    review = commands.add_parser("review", help="Serve only the restricted read-only review API")
    review.add_argument("--home", type=Path, required=True)
    review.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    if args.command == "inventory":
        output: Any = asdict(inspect_staging_archive(args.archive))
    elif args.command == "plan":
        output = approval_document(
            args.archive,
            {"projects": _load(args.projects), "roots": args.root, "root_mappings": args.map_root},
        )
    elif args.command == "restore":
        home = restore_approved(args.archive, args.destination, _load(args.approval))
        output = {"home": str(home), "state": "paused_review", "activation_allowed": False}
    else:
        if args.port == 8420 or not 1024 <= args.port <= 65535:
            parser.error("Use an isolated unprivileged review port, never desktop port 8420")
        if not args.home.is_absolute() or args.home.resolve(strict=True) != args.home:
            parser.error("Review home must be absolute and symlink-free")
        import uvicorn

        from atc.backup.review import create_review_app

        uvicorn.run(create_review_app(args.home), host="127.0.0.1", port=args.port)
        return
    sys.stdout.write(json.dumps(output, indent=2) + "\n")


if __name__ == "__main__":
    main()
