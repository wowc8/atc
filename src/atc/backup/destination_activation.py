"""Private retained destination activation; disk records alone never grant custody."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from atc.backup.activation import _read
from atc.backup.destination_construction import SourceConstruction, retained
from atc.core.maintenance import MaintenanceRefused


def activate(app: Any, owner: int) -> dict[str, Any]:
    source = getattr(app.state, "restored_construction", None)
    receipt = getattr(app.state, "restored_receipt", None)
    lease = app.state.home_lease
    gate = app.state.maintenance
    if (
        not isinstance(source, SourceConstruction)
        or not isinstance(receipt, dict)
        or source.destination != lease.home
        or not lease.ready
        or not lease.replacement
        or not gate.fenced
        or not app.state.replacement_pending
        or type(owner) is not int
        or owner != lease.native_generation
    ):
        raise MaintenanceRefused("destination_custody_missing")
    source.validate_roots()
    retained(source.home, source.fd)
    retained(lease.home, lease.fd)
    selection = json.loads(_read(source.home, ".atc/selected-home.json"))
    local = json.loads(_read(lease.home, ".atc/destination-selection.json"))
    intent = json.loads(_read(source.home, ".atc/maintenance-intent.json"))
    phase = json.loads(_read(source.home, ".atc/transaction-state.json"))
    checkpoint_bytes = _read(source.home, ".atc/restored-source-checkpoint.json")
    checkpoint = json.loads(checkpoint_bytes)
    ready = json.loads(_read(source.home, ".atc/restored-destination-ready.json"))
    old = intent.get("current_generation")
    if (
        type(old) is not int
        or old <= 0
        or owner != old + 1
        or type(intent.get("candidate_generation")) is not int
        or intent["candidate_generation"] != owner
        or type(intent.get("rollback_generation")) is not int
        or intent["rollback_generation"] != old + 2
        or intent.get("purpose") != "restore_activation"
        or selection != local
        or type(selection.get("version")) is not int
        or selection["version"] != 1
        or selection.get("state") != "destination_selected"
        or selection.get("source_home") != str(source.home)
        or selection.get("home") != str(lease.home)
        or type(selection.get("native_generation")) is not int
        or selection["native_generation"] != owner
        or type(selection.get("source_generation")) is not int
        or selection["source_generation"] != old
        or selection.get("identity") != [gate.instance_id, gate.generation]
        or selection.get("destination") != receipt
        or selection.get("agents_paused") is not True
        or selection.get("auto_resume") is not False
        or phase.get("phase") != f"restore_destination_handoff_committed_{owner}"
        or selection.get("source_checkpoint_sha256") != hashlib.sha256(checkpoint_bytes).hexdigest()
        or checkpoint.get("destination") != receipt
        or ready.get("state") != "destination_ready_paused"
        or ready.get("identity") != selection["identity"]
        or type(ready.get("native_generation")) is not int
        or ready["native_generation"] != owner
        or ready.get("destination") != receipt
        or ready.get("admission_fenced") is not True
        or ready.get("agents_paused") is not True
        or ready.get("auto_resume") is not False
        or any(
            not isinstance(selection.get(key), str)
            or not selection[key]
            or selection[key] != checkpoint.get(key)
            or selection[key] != ready.get(key)
            for key in ("operation_id", "transaction_id")
        )
    ):
        raise MaintenanceRefused("destination_commit_missing")
    # The source phase intentionally advanced; all construction-time immutable
    # bindings, including checkpoint bytes, must remain exactly as granted.
    for name, expected in source.snapshots:
        if name == ".atc/transaction-state.json":
            continue
        if _read(source.home, name) != expected:
            raise MaintenanceRefused("destination_source_changed")
        if name == ".atc/native-checkpoint/complete.json" and (
            hashlib.sha256(expected).hexdigest() != selection.get("checkpoint_sha256")
        ):
            raise MaintenanceRefused("destination_checkpoint_changed")
    for root in (source.home, lease.home):
        if os.path.lexists(root / ".atc/maintenance-intent.cleanup-pending"):
            raise MaintenanceRefused("destination_cleanup_uncertain")
    # This operation has no await between final validation and unfencing. Native
    # treats lost acknowledgement as possibly activated, never auto-rolls back.
    gate.fenced = False
    app.state.replacement_pending = False
    return {"activated": True, "selection": selection, "agents_paused": True, "auto_resume": False}


def guard_selection(home: Path) -> None:
    """Ordinary Python starts must not bypass pending selection after cleanup.

    CLI routing from a selected source is deliberately refused; the desktop
    resolver selects ATC_HOME. No process is adopted or killed from marker data.
    """
    source_marker = home / ".atc/selected-home.json"
    if os.path.lexists(source_marker):
        raise ValueError("selected_home_requires_desktop_routing")
    marker = home / ".atc/destination-selection.json"
    if not os.path.lexists(marker):
        return
    record = json.loads(_read(home, ".atc/destination-selection.json"))
    source = Path(record["source_home"])
    if (
        source.resolve(strict=True) != source
        or record.get("home") != str(home)
        or record.get("state") != "destination_selected"
        or record.get("agents_paused") is not True
        or record.get("auto_resume") is not False
        or json.loads(_read(home, ".atc/destination-complete.json")) != record
        or json.loads(_read(source, ".atc/selected-home.json")) != record
        or json.loads(_read(source, ".atc/selected-home-complete.json")) != record
    ):
        raise ValueError("destination_recovery_required")
