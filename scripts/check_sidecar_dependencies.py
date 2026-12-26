"""Reject incomplete build interpreters before PyInstaller silently omits imports."""

from __future__ import annotations

import importlib
import importlib.metadata
import sys
import tomllib
from pathlib import Path

from packaging.requirements import Requirement


def check() -> None:
    project = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    for raw in project["project"]["dependencies"]:
        requirement = Requirement(raw)
        if requirement.marker and not requirement.marker.evaluate():
            continue
        version = importlib.metadata.version(requirement.name)
        if version not in requirement.specifier:
            raise RuntimeError(
                f"{requirement.name} {version} does not satisfy {requirement.specifier}"
            )
    # Dynamic Uvicorn imports are critical in both normal and maintenance modes.
    for module in (
        "uvicorn",
        "uvicorn.loops.auto",
        "uvicorn.lifespan.on",
        "uvicorn.protocols.http.auto",
        "fastapi",
        "aiosqlite",
        "PyInstaller",
    ):
        importlib.import_module(module)


if __name__ == "__main__":
    try:
        check()
    except (ImportError, importlib.metadata.PackageNotFoundError, RuntimeError) as exc:
        raise SystemExit(f"Incomplete sidecar build interpreter {sys.executable}: {exc}") from exc
