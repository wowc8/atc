"""Bounded, read-only instruction-file snapshots (never a filesystem browser)."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

CONTEXT_FILE_NAMES = ("AGENTS.md", "CLAUDE.md")
MAX_CONTEXT_BYTES = 64 * 1024


class SavedContextFile(BaseModel):
    name: str
    status: Literal["available", "missing", "unavailable", "too_large", "unsupported"]
    content: str | None = None


class SavedContextFiles(BaseModel):
    status: Literal["available", "unavailable"]
    source: Literal["repository", "deployment"]
    message: str
    files: list[SavedContextFile] = []


def _open_root(root: Path) -> int:
    """Pin the root with no-follow descriptors, including every ancestor.

    Only platform /tmp and /var aliases are canonicalized (macOS uses /private).
    All user-controlled root components, files and manifests fail closed on links
    and replacement races. Relative paths are never interpreted against API cwd.
    """
    if not root.is_absolute() or ".." in root.parts:
        raise OSError("Unavailable root")
    canonical = root
    for alias in (Path("/tmp"), Path("/var")):
        if root.is_relative_to(alias):
            canonical = alias.resolve(strict=True) / root.relative_to(alias)
            break
    descriptor = os.open(canonical.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in canonical.parts[1:]:
            child = os.open(
                part,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=descriptor,
            )
            os.close(descriptor)
            descriptor = child
        return descriptor
    except OSError:
        os.close(descriptor)
        raise


def _read_text(root_fd: int, name: str) -> SavedContextFile:
    """Read one internal allowlisted name, at most MAX_CONTEXT_BYTES + 1 bytes."""
    try:
        descriptor = os.open(
            name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=root_fd,
        )
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                return SavedContextFile(name=name, status="unsupported")
            if info.st_size > MAX_CONTEXT_BYTES:
                return SavedContextFile(name=name, status="too_large")
            with os.fdopen(descriptor, "rb", closefd=False) as stream:
                raw = stream.read(MAX_CONTEXT_BYTES + 1)
        finally:
            os.close(descriptor)
        if len(raw) > MAX_CONTEXT_BYTES:
            return SavedContextFile(name=name, status="too_large")
        text = raw.decode("utf-8")
        if any(ord(char) < 32 and char not in "\n\r\t" for char in text):
            return SavedContextFile(name=name, status="unsupported")
        return SavedContextFile(name=name, status="available", content=text)
    except FileNotFoundError:
        return SavedContextFile(name=name, status="missing")
    except UnicodeDecodeError:
        return SavedContextFile(name=name, status="unsupported")
    except OSError:
        return SavedContextFile(name=name, status="unavailable")


def read_saved_context_files(
    root: Path,
    source: Literal["repository", "deployment"],
    deployment_identity: tuple[str, str] | None = None,
) -> SavedContextFiles:
    """Read fixed instruction names; manifest paths never become read targets."""
    unavailable = SavedContextFiles(
        status="unavailable",
        source=source,
        message=(
            "Saved repository is unavailable on this server."
            if source == "repository"
            else "Saved local instructions are unavailable or cannot be verified."
        ),
    )
    try:
        root_fd = _open_root(root)
    except (OSError, RuntimeError, ValueError):
        return unavailable
    try:
        if deployment_identity is not None:
            identity, session_type = deployment_identity
            manifest = _read_text(root_fd, ".manifest.json")
            if manifest.status != "available" or manifest.content is None:
                return unavailable
            try:
                metadata = json.loads(manifest.content)
            except (ValueError, RecursionError):
                return unavailable
            if not isinstance(metadata, dict) or (
                metadata.get("session_id") != identity
                or metadata.get("session_type") != session_type
            ):
                return unavailable
        return SavedContextFiles(
            status="available",
            source=source,
            message="Read-only saved files, not a live view of the agent's prompt.",
            files=[_read_text(root_fd, name) for name in CONTEXT_FILE_NAMES],
        )
    finally:
        os.close(root_fd)
