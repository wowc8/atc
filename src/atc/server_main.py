"""Sidecar entry point — starts uvicorn server."""
import glob
import multiprocessing
import os
import sys

# When running as a macOS .app bundle, the PATH is minimal (/usr/bin:/bin).
# Expand it to include common locations for claude CLI, tmux, git, etc.
_EXTRA_PATHS = [
    # Homebrew (Apple Silicon)
    "/opt/homebrew/bin",
    "/opt/homebrew/sbin",
    # Homebrew (Intel)
    "/usr/local/bin",
    "/usr/local/sbin",
    # nvm default (common Claude Code install location)
    os.path.expanduser("~/.nvm/versions/node/*/bin"),
    # npm global
    os.path.expanduser("~/.npm-global/bin"),
    os.path.expanduser("~/Library/Application Support/Claude/bin"),
    os.path.expanduser("~/.claude/bin"),
    # Standard unix
    "/usr/bin",
    "/bin",
    "/usr/sbin",
    "/sbin",
]

# Resolve glob patterns (e.g. nvm node versions)
expanded = []
for p in _EXTRA_PATHS:
    if "*" in p:
        expanded.extend(sorted(glob.glob(p), reverse=True))  # newest version first
    else:
        expanded.append(p)

current_path = os.environ.get("PATH", "")
extra = ":".join(p for p in expanded if p not in current_path)
os.environ["PATH"] = extra + (":" + current_path if current_path else "")

if __name__ == "__main__":
    multiprocessing.freeze_support()
    # Dispatch before constructing normal settings, services, or database state.
    # The frozen executable is also the native-selected maintenance worker.
    if sys.argv[1:2] == ["--startup-reconciliation"]:
        from atc.core.startup_reconciliation import main

        del sys.argv[1]
    elif sys.argv[1:2] == ["--maintenance-review-worker"]:
        from atc.core.paused_candidate import main

        del sys.argv[1]
    elif sys.argv[1:2] == ["--maintenance-generation-worker"]:
        from atc.backup.generation_worker import main

        del sys.argv[1]
    elif sys.argv[1:2] == ["--recovery-fresh-source"]:
        from atc.backup.fresh_recovery import main

        del sys.argv[1]
    elif sys.argv[1:2] == ["--maintenance-restored-candidate"]:
        from atc.backup.restored_runtime import main

    else:
        # The factory authenticates inherited replacement admission before any
        # settings/resources; ordinary startup still refuses unresolved intent.
        from atc.api.app import main

    main()
