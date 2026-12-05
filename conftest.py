from __future__ import annotations

import pytest


# This is an operator-invoked connectivity/signing smoke check that may use
# real credentials and network access. It is intentionally outside pytest.
collect_ignore = ["weekend_grid_bot/test_dry_run.py"]


@pytest.fixture(autouse=True)
def _isolate_live_pending_grid_journal(tmp_path, monkeypatch):
    """Tests must never read or write the production pending-grid journal."""
    import live_trading.execution as execution_module

    monkeypatch.setattr(
        execution_module,
        "PENDING_GRID_WRITES_PATH",
        str(tmp_path / "pending_grid_writes.json"),
    )
