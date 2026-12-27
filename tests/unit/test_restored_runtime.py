"""Restored private authority never clears ordinary startup blockers."""

from pathlib import Path

import pytest

from tests.unit.test_restored_generation import prepared

pytest_plugins = ["tests.unit.test_portable_restore", "tests.unit.test_recovery_wizard"]


async def test_private_revalidation_and_ordinary_guard(source, disposable_home):
    from atc.backup.restored_generation import materialize_generation
    from atc.backup.restored_runtime import authorized, validate
    from atc.backup.review import guard_incomplete
    from atc.core.home_ownership import HomeLease

    home, prepared_record = await prepared(source)
    receipt = materialize_generation(home, prepared_record["transaction_id"])
    candidate = Path(receipt["home"])
    lease = HomeLease(candidate)
    try:
        assert validate(candidate, lease.fd, receipt["transaction_id"]) == receipt
        assert not authorized(candidate)
        with pytest.raises(ValueError):
            guard_incomplete(candidate)
        with pytest.raises(ValueError):
            validate(candidate, lease.fd, "wrong-transaction")
        with (candidate / "atc.db").open("ab") as out:
            out.write(b"changed")
        with pytest.raises(ValueError):
            validate(candidate, lease.fd, receipt["transaction_id"])
    finally:
        lease.close()


def test_environment_is_not_authority(tmp_path, monkeypatch):
    from atc.backup.restored_runtime import authorized

    monkeypatch.setenv("ATC_RESTORED_TRANSACTION", "pretend")
    assert not authorized(tmp_path)
