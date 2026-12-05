"""Test-only defaults for lightweight LiveEngine fixtures."""

from __future__ import annotations

import pytest

from live_trading.engine import LiveEngine


@pytest.fixture(autouse=True)
def lightweight_live_engine_persist_state_default(monkeypatch):
    """Give ``LiveEngine.__new__`` fixtures an isolated persistence default.

    Production instances set ``persist_state`` on each instance in ``__init__``.
    Several focused unit tests intentionally skip that constructor, so expose
    the same non-persistent default only for the duration of each test.  Using
    ``monkeypatch`` here prevents one test module from permanently mutating the
    production class object for the rest of the pytest process.
    """

    monkeypatch.setattr(LiveEngine, "persist_state", False, raising=False)
