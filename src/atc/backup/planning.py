"""027 pure, library-only path review. No IO and no mutation/apply capability.

Inputs are a complete, reviewed typed inventory, NOT slice 1's capped reference
report. No archive/database adapter is supplied here. A future adapter must bind
this inventory to the exact supported artifact and include projects without repos.
All paths are lexical POSIX paths; local existence/symlinks remain unverified.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal


@dataclass(frozen=True)
class ProjectReference:
    project_id: str
    repo_path: str | None


@dataclass(frozen=True)
class ContextReference:
    record_id: str
    scope: Literal["global", "project", "session"]
    entry_type: str
    serialized_value: str
    project_id: str | None = None
    session_id: str | None = None


@dataclass(frozen=True)
class MappingInventory:
    projects: tuple[ProjectReference, ...] = ()
    contexts: tuple[ContextReference, ...] = ()
    schema_policy: str = "exact-current-schema-v1"
    complete: bool = False


@dataclass(frozen=True)
class ProjectDecision:
    project_id: str
    action: Literal["map", "detach"]
    destination: str | None = None


@dataclass(frozen=True)
class RootMapping:
    source: str
    destination: str


@dataclass(frozen=True)
class ProjectReview:
    project_id: str
    source: str | None
    action: Literal["map", "detach"]
    destination: str | None


@dataclass(frozen=True)
class ContextReview:
    reference: ContextReference
    status: str
    destination: str | None
    availability: str = "not_checked"


@dataclass(frozen=True)
class PathPlan:
    projects: tuple[ProjectReview, ...]
    contexts: tuple[ContextReview, ...]
    chosen_local_roots: tuple[str, ...]
    root_mappings: tuple[RootMapping, ...]
    plan_version: Literal[1] = 1
    activation_allowed: Literal[False] = False
    database_action: str = "preserve_whole_database_and_history_unchanged"
    blockers: tuple[str, ...] = (
        "planner_only_no_apply_or_activation",
        "artifact_binding_and_inventory_adapter_not_implemented",
        "local_availability_symlinks_and_access_not_verified",
        "staged_runtime_reset_not_implemented",
        "new_home_paused_recovery_and_restart_coordinator_not_implemented",
    )


def _text(value: object) -> str:
    if not isinstance(value, str) or not value or any(ord(c) < 32 for c in value):
        raise ValueError("Expected nonempty text without control characters")
    return value


def _path(value: str) -> PurePosixPath:
    _text(value)
    path = PurePosixPath(value)
    if (
        not value.startswith("/")
        or value.startswith("//")
        or "\\" in value
        or ".." in path.parts
        or str(path) != value
    ):
        raise ValueError("Expected canonical absolute POSIX path without traversal")
    return path


def _key(value: str) -> PurePosixPath:
    return PurePosixPath(unicodedata.normalize("NFC", value).casefold())


def _disjoint(paths: tuple[str, ...]) -> None:
    # Conservative case/Unicode collision policy, even on case-sensitive volumes.
    for i, value in enumerate(paths):
        for other in paths[:i]:
            a, b = _key(value), _key(other)
            if a.is_relative_to(b) or b.is_relative_to(a):
                raise ValueError("Ambiguous path prefix/case/Unicode collision")


def _within(value: str, roots: tuple[str, ...]) -> None:
    path = _path(value)
    if not any(path.is_relative_to(_path(root)) for root in roots):
        raise ValueError("Destination must be inside an explicitly chosen local root")


def plan_paths(
    inventory: MappingInventory,
    decisions: tuple[ProjectDecision, ...],
    chosen_local_roots: tuple[str, ...],
    root_mappings: tuple[RootMapping, ...] = (),
) -> PathPlan:
    """Review candidates only; every inventory project needs explicit map/detach.

    Does not inspect even chosen roots. No stat/resolve, config, DB, archive,
    providers, hooks, cloning, history rewriting, file copies, or activation.
    Detach is a planning decision, NOT an implemented persistent paused state.
    Caller-provided completeness/schema declarations are not validation tokens.
    """
    if inventory.complete is not True or inventory.schema_policy != "exact-current-schema-v1":
        raise ValueError("Complete supported typed inventory required")
    for root in chosen_local_roots:
        _path(root)
    _disjoint(chosen_local_roots)
    for mapping in root_mappings:
        _path(mapping.source)
        _within(mapping.destination, chosen_local_roots)
    _disjoint(tuple(m.source for m in root_mappings))
    _disjoint(tuple(m.destination for m in root_mappings))

    projects = {_text(p.project_id): p for p in inventory.projects}
    selected = {_text(d.project_id): d for d in decisions}
    if (
        len(projects) != len(inventory.projects)
        or len(selected) != len(decisions)
        or set(projects) != set(selected)
    ):
        raise ValueError("Exactly one explicit decision required for every project")
    reviews: list[ProjectReview] = []
    for project in inventory.projects:
        if project.repo_path is not None:
            _text(project.repo_path)  # Preserve noncanonical source paths for detach review.
        decision = selected[project.project_id]
        if decision.action == "map":
            if decision.destination is None:
                raise ValueError("Mapped project requires destination")
            _within(decision.destination, chosen_local_roots)
        elif decision.action != "detach" or decision.destination is not None:
            raise ValueError("Invalid map/detach decision")
        reviews.append(
            ProjectReview(
                project.project_id, project.repo_path, decision.action, decision.destination
            )
        )
    _disjoint(tuple(p.destination for p in reviews if p.destination is not None))

    seen: set[str] = set()
    contexts: list[ContextReview] = []
    for context in inventory.contexts:
        cid = _text(context.record_id)
        _text(context.entry_type)
        _text(context.serialized_value)
        if cid in seen:
            raise ValueError("Duplicate context identity")
        seen.add(cid)
        if context.scope == "global":
            valid_scope = context.project_id is None and context.session_id is None
        elif context.scope == "project":
            valid_scope = context.project_id in projects and context.session_id is None
        elif context.scope == "session":
            valid_scope = (
                context.project_id in projects
                and isinstance(context.session_id, str)
                and bool(context.session_id)
            )
        else:
            valid_scope = False
        if not valid_scope:
            raise ValueError("Invalid context scope ownership")
        status, destination = "review_required", None
        if context.entry_type not in ("file", "path"):
            status = "untouched_non_path"
        elif context.project_id is not None and selected[context.project_id].action == "detach":
            status = "detached_project"
        else:
            # Only scalar JSON strings in typed fields. Never walk JSON or replace text.
            try:
                value = json.loads(context.serialized_value)
                source = _path(value) if isinstance(value, str) else None
            except ValueError:
                source = None
            candidates = list(root_mappings)
            if context.project_id is not None:
                project = projects[context.project_id]
                decision = selected[context.project_id]
                if project.repo_path is not None and decision.destination is not None:
                    # Explicit project choice overrides generic roots for owned context.
                    try:
                        repo = _path(project.repo_path)
                    except ValueError:
                        repo = None
                    if source is not None and repo is not None and source.is_relative_to(repo):
                        candidates = [RootMapping(str(repo), decision.destination)]
            if source is not None:
                for mapping in candidates:
                    source_root = _path(mapping.source)
                    if source.is_relative_to(source_root):
                        destination = str(
                            _path(mapping.destination) / source.relative_to(source_root)
                        )
                        _within(destination, chosen_local_roots)
                        status = "mapped_candidate"
                        break
        contexts.append(ContextReview(context, status, destination))
    return PathPlan(tuple(reviews), tuple(contexts), chosen_local_roots, root_mappings)
