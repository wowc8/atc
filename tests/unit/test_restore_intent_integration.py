"""Combined restored receipt authority and universal startup refusal seam."""

import os
from pathlib import Path

import pytest

from tests.unit.restored_source_binding import trusted_source
from tests.unit.test_restored_generation import prepared

pytest_plugins = ["tests.unit.test_portable_restore", "tests.unit.test_recovery_wizard"]


@pytest.mark.parametrize(
    "blocker", [None, "maintenance-intent.json", "maintenance-intent.cleanup-pending"]
)
async def test_restored_construction_never_adopts_native_intent(
    source, disposable_home, monkeypatch, tmp_path, blocker
):
    from atc.backup.restored_generation import materialize_generation
    from atc.backup.restored_runtime import authorized, create_app
    from atc.backup.review import review_home
    from atc.core.home_ownership import HomeLease

    home, record = await prepared(source)
    receipt = materialize_generation(home, record["transaction_id"])
    candidate = Path(receipt["home"])
    native = tmp_path / "native"
    native.mkdir()
    monkeypatch.setenv("HOME", str(native))
    monkeypatch.setenv("ATC_HOME", str(candidate))
    retained = HomeLease(candidate)
    inherited = os.dup(retained.fd)
    monkeypatch.setenv("ATC_REPLACEMENT_LEASE", str(inherited))
    monkeypatch.setenv("ATC_REPLACEMENT_GENERATION", "2")
    monkeypatch.setenv("ATC_RESTORED_TRANSACTION", receipt["transaction_id"])
    if blocker:
        (native / ".atc").mkdir()
        (native / ".atc" / blocker).write_text("unresolved")
    app = None
    with trusted_source(monkeypatch, tmp_path / "live-source", receipt):
        try:
            if blocker:
                with pytest.raises(ValueError, match="maintenance_recovery_required"):
                    create_app()
                assert (native / ".atc" / blocker).read_text() == "unresolved"
            else:
                app = create_app()
                assert app.state.home_lease.instance_id == receipt["identity"]["instance_id"]
                assert app.state.home_lease.generation == receipt["identity"]["generation"]
                assert app.state.maintenance.fenced
                assert app.state.replacement_pending
                # Construction context cannot authorize later ordinary startup or lease checks.
                assert not authorized(candidate)
                with pytest.raises(ValueError):
                    app.state.home_lease.validate_replacement()
            with pytest.raises(ValueError):
                review_home()
            assert not authorized(candidate)
            assert (candidate / ".atc-staging-incomplete.json").exists()
        finally:
            if app is not None:
                app.state.home_lease.close()
            # Failed adoption leaves the caller-owned descriptor unchanged.
            try:
                inherited_info = os.fstat(inherited)
                retained_info = os.fstat(retained.fd)
            except OSError:
                pass
            else:
                if (inherited_info.st_dev, inherited_info.st_ino) == (
                    retained_info.st_dev, retained_info.st_ino
                ):
                    os.close(inherited)
            retained.close()
