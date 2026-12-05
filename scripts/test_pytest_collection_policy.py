"""Regression checks for pytest/manual-operation collection boundaries."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONFTEST = ROOT / "conftest.py"
MANUAL_DRY_RUN = ROOT / "weekend_grid_bot" / "test_dry_run.py"


def test_credentialed_dry_run_probe_is_excluded_from_pytest_collection() -> None:
    conftest = CONFTEST.read_text(encoding="utf-8")
    assert 'collect_ignore = ["weekend_grid_bot/test_dry_run.py"]' in conftest


def test_credentialed_dry_run_probe_declares_itself_non_test() -> None:
    source = MANUAL_DRY_RUN.read_text(encoding="utf-8")
    assert "__test__ = False" in source
    assert "operator-invoked smoke check, not a pytest test" in source


if __name__ == "__main__":
    test_credentialed_dry_run_probe_is_excluded_from_pytest_collection()
    test_credentialed_dry_run_probe_declares_itself_non_test()
    print("test_pytest_collection_policy OK")
