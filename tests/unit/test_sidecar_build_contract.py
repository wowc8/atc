"""Release recipe must reject missing runtime distributions, not emit a broken binary."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_release_build_dependency_preflight_rejects_missing_uvicorn(monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "sidecar_deps", ROOT / "scripts/check_sidecar_dependencies.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    original = module.importlib.metadata.version

    def version(name):
        if name == "uvicorn":
            raise module.importlib.metadata.PackageNotFoundError(name)
        return original(name)

    monkeypatch.setattr(module.importlib.metadata, "version", version)
    with pytest.raises(module.importlib.metadata.PackageNotFoundError, match="uvicorn"):
        module.check()
    recipe = (ROOT / "scripts/build_sidecar.sh").read_text()
    assert recipe.index('"$PYTHON" "$SCRIPT_DIR/check_sidecar_dependencies.py"') < recipe.index(
        '"$PYTHON" -m PyInstaller'
    )


def test_frozen_worker_dispatch_precedes_normal_factory(monkeypatch):
    import runpy
    import sys
    import types

    calls = []
    worker = types.ModuleType("atc.core.paused_candidate")
    worker.main = lambda: calls.append(sys.argv[1:])
    monkeypatch.setitem(sys.modules, "atc.core.paused_candidate", worker)
    monkeypatch.setattr(
        sys, "argv", ["atc-server", "--maintenance-review-worker", "home", "3", "4", "{}"]
    )
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    runpy.run_path(str(ROOT / "src/atc/server_main.py"), run_name="__main__")
    assert calls == [["home", "3", "4", "{}"]]
