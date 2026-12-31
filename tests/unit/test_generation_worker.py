"""Frozen-sidecar materialization dispatch never enters normal runtime startup."""

from __future__ import annotations

import json
import socket
from typing import TYPE_CHECKING
from unittest.mock import patch

if TYPE_CHECKING:
    from pathlib import Path

import pytest

from atc.backup.generation_worker import run


def test_worker_reports_receipt_on_private_channel(tmp_path: Path) -> None:
    parent, child = socket.socketpair()
    receipt = {"state": "generation_materialized", "agents_paused": True}
    try:
        with patch(
            "atc.backup.generation_worker.materialize_generation", return_value=receipt
        ) as call:
            run([str(tmp_path), "transaction", str(child.fileno())])
        call.assert_called_once_with(tmp_path, "transaction")
        assert json.loads(parent.recv(65536)) == receipt
    finally:
        parent.close()
        child.close()


def test_worker_failure_never_reports_success(tmp_path: Path) -> None:
    parent, child = socket.socketpair()
    try:
        with (
            patch(
                "atc.backup.generation_worker.materialize_generation",
                side_effect=ValueError("stale"),
            ),
            pytest.raises(ValueError, match="stale"),
        ):
            run([str(tmp_path), "transaction", str(child.fileno())])
    finally:
        parent.close()
        child.close()


def test_worker_rejects_wrong_arguments() -> None:
    with pytest.raises(ValueError):
        run([])
