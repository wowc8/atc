"""Current routing-home policy, explicitly bound by existing restore authority."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any

import yaml

from atc.backup.activation import _read

# Transport and database ownership are destination-local. Archived YAML, SQL
# config and checkpoint/config-reference artifacts are never settings inputs.
SECTIONS = frozenset(
    {
        "tower",
        "resource_monitor",
        "github",
        "token_tracker",
        "heartbeat",
        "logging",
        "sentry",
        "agent_provider",
        "qa_loop",
        "backup",
    }
)


def _owned(path: Path) -> None:
    info = path.stat(follow_symlinks=False)
    if info.st_uid != os.getuid() or info.st_mode & 0o022 or stat.S_ISLNK(info.st_mode):
        raise ValueError("restore_local_policy_ownership")


def _local(source: Path) -> dict[str, Any]:
    if source.resolve(strict=True) != source or not source.is_dir():
        raise ValueError("restore_local_policy_source")
    _owned(source)
    # A selected destination is not an original local configuration root. Do not
    # silently default or guess another root across nested restores.
    if any(
        os.path.lexists(source / name)
        for name in (
            ".atc/destination-selection.json",
            ".atc-review.json",
            ".atc-activation-pending.json",
            "generation-receipt.json",
        )
    ):
        raise ValueError("restore_local_policy_binding_unavailable")
    merged: dict[str, Any] = {}
    for name in ("config.yaml", "config.local.yaml"):
        path = source / name
        if not os.path.lexists(path):
            continue  # Optional on the explicitly bound local home, as ordinarily.
        _owned(path)
        values = yaml.safe_load(_read(source, name, limit=1024 * 1024))
        if values is None:
            continue
        if not isinstance(values, dict):
            raise ValueError("restore_local_policy_invalid")
        for key in SECTIONS & values.keys():
            value = values[key]
            if isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key].update(value)
            else:
                merged[key] = value
    return merged


def restored_policy(home: Path) -> dict[str, Any] | None:
    """None means ordinary/fresh startup; an empty bound policy is still restored.

    Called after destination leasing, before settings or runtime construction.
    No disk record alone grants the private construction capability.
    """
    from atc.backup import restored_runtime
    from atc.backup.destination_activation import guard_selection

    if restored_runtime.authorized(home):
        source = restored_runtime.policy_source(home)
        return _local(source)
    if os.path.lexists(home / ".atc/destination-selection.json"):
        _owned(home / ".atc")
        record = json.loads(_read(home, ".atc/destination-selection.json"))
        source = Path(record["source_home"])
        _owned(source / ".atc")
        guard_selection(home)
        return _local(source)
    from atc.backup.restored_generation import RECEIPT

    if os.path.lexists(home / RECEIPT):
        raise ValueError("restore_local_policy_binding_unavailable")
    return None
