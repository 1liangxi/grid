from __future__ import annotations

from datetime import datetime, timezone

import pytest

from live_trading.execution_comparison import ComparisonMockExecution
from live_trading.mock_execution import MockExecution
from live_trading.replay_engine import (
    DEFAULT_EXECUTION_PROFILE,
    _handle_replay_tick_error,
    execution_factory_for_profile,
)


def test_default_replay_profile_supports_current_trend_lifecycle() -> None:
    assert DEFAULT_EXECUTION_PROFILE == "legacy_mock_compatible"
    assert execution_factory_for_profile(DEFAULT_EXECUTION_PROFILE) is ComparisonMockExecution
    for method in (
        "place_market_entry",
        "reconcile_market_entry",
        "confirm_protective_stop",
        "emergency_flatten_known",
    ):
        assert hasattr(ComparisonMockExecution, method)


def test_plain_mock_is_only_explicit_diagnostic_profile() -> None:
    assert execution_factory_for_profile("default_mock") is MockExecution
    assert not hasattr(MockExecution, "place_market_entry")


def test_replay_tick_errors_fail_closed_by_default() -> None:
    events = []
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(RuntimeError, match="replay tick failed"):
        _handle_replay_tick_error(
            events,
            now,
            ValueError("broken lifecycle"),
            continue_on_error=False,
        )
    assert events[-1]["type"] == "error"
    assert "ValueError" in events[-1]["error"]


def test_replay_tick_errors_can_continue_only_when_explicit() -> None:
    events = []
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert _handle_replay_tick_error(
        events,
        now,
        ValueError("diagnostic"),
        continue_on_error=True,
    ) is False
    assert events[-1]["type"] == "error"
