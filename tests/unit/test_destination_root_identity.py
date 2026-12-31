from pathlib import Path

import pytest

from atc.backup.destination_construction import SourceConstruction


@pytest.mark.parametrize("replaced", ["source", "destination"])
def test_dual_root_identity_survives_matching_path_replacement(tmp_path: Path, replaced: str):
    source, destination = (tmp_path / "source"), (tmp_path / "destination")
    source.mkdir()
    destination.mkdir()
    authority = SourceConstruction(source, -1, destination, ())
    authority.validate_roots()
    root = tmp_path / replaced
    root.rename(tmp_path / f"{replaced}-retired")
    root.mkdir()
    with pytest.raises(ValueError, match="restore_root_identity_changed"):
        authority.validate_roots()
