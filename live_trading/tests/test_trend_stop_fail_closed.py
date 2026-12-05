from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from live_trading.engine import LiveEngine, TrendLeg
from weekend_grid_bot.sodex_client import SIDE_BUY


class Recorder:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []
        self.errors: list[tuple[str, str]] = []

    def event(self, kind: str, *args, **kwargs) -> None:
        payload = dict(kwargs)
        if args:
            payload["args"] = args
        self.events.append((kind, payload))

    def error(self, kind: str, message: str, **kwargs) -> None:
        self.errors.append((kind, message))


class StopClient:
    def __init__(self, execution: "StopExecution", *, remove_on_cancel: bool) -> None:
        self.execution = execution
        self.remove_on_cancel = remove_on_cancel
        self.cancel_calls = 0

    def cancel_order(self, symbol_id: int, order: dict) -> None:
        self.cancel_calls += 1
        if self.remove_on_cancel:
            self.execution.orders = [
                row for row in self.execution.orders
                if row.get("clOrdID") != order.get("clOrdID")
            ]
        else:
            raise RuntimeError("ambiguous cancel")


class StopExecution:
    def __init__(self, *, remove_on_cancel: bool) -> None:
        self.orders = [
            {
                "clOrdID": "wkg-sl-BTC-live",
                "orderID": "stop-1",
                "side": 2,
            }
        ]
        client = StopClient(self, remove_on_cancel=remove_on_cancel)
        self.states = {"BTC": SimpleNamespace(client=client, symbol_id=1)}
        self.client = client
        self.flatten_calls = 0

    def flatten_position(self, coin: str) -> bool:
        self.flatten_calls += 1
        return True

    def get_open_orders_for(self, coin: str) -> list[dict]:
        return [dict(row) for row in self.orders]


def make_engine(*, remove_on_cancel: bool) -> tuple[LiveEngine, StopExecution, Recorder, Recorder, list[str]]:
    engine = LiveEngine.__new__(LiveEngine)
    execution = StopExecution(remove_on_cancel=remove_on_cancel)
    logger = Recorder()
    notifier = Recorder()
    saves: list[str] = []
    engine.execution = execution
    engine.logger = logger
    engine.notifier = notifier
    engine.dry_run = False
    engine.persist_state = False
    engine.account_safety_latched = False
    engine.account_safety_reason = ""
    engine.last_trend_stop_utc = {}
    engine.trend_leg = TrendLeg(
        coin="BTC",
        side=SIDE_BUY,
        qty=1.0,
        entry=100.0,
        stop=95.0,
        equity_at_entry=10_000.0,
        started_at=datetime(2026, 9, 1, tzinfo=timezone.utc),
    )
    engine._save_state = lambda: saves.append("saved")
    engine._now = lambda: datetime(2026, 9, 12, tzinfo=timezone.utc)
    return engine, execution, logger, notifier, saves


def test_trend_stop_keeps_state_and_latches_when_stale_stop_cannot_be_confirmed_absent() -> None:
    engine, execution, logger, notifier, saves = make_engine(remove_on_cancel=False)
    with patch("live_trading.engine.time.sleep", return_value=None):
        engine._stop_trend("trend_exit")

    assert execution.flatten_calls == 1
    assert execution.client.cancel_calls == 1
    assert engine.trend_leg is not None
    assert engine.account_safety_latched is True
    assert "stale trend stop" in engine.account_safety_reason
    assert saves
    assert any(
        kind == "trend_stop_pending" and data.get("detail") == "stale_stop_not_confirmed_absent"
        for kind, data in logger.events
    )
    assert not any(kind == "trend_stop" for kind, _ in logger.events)
    assert notifier.errors


def test_trend_stop_clears_leg_only_after_stop_is_stably_absent() -> None:
    engine, execution, logger, notifier, saves = make_engine(remove_on_cancel=True)
    with patch("live_trading.engine.time.sleep", return_value=None):
        engine._stop_trend("trend_exit")

    assert execution.flatten_calls == 1
    assert execution.client.cancel_calls == 1
    assert engine.trend_leg is None
    assert engine.account_safety_latched is False
    assert any(kind == "trend_stop" for kind, _ in logger.events)
    assert not notifier.errors


def test_live_tick_fails_before_snapshot_or_any_legacy_decision_path() -> None:
    engine = LiveEngine.__new__(LiveEngine)
    engine.dry_run = False
    touched = {"snapshot": False}

    class Guard:
        def snapshot(self):
            touched["snapshot"] = True
            raise AssertionError("snapshot must not be reached")

    engine.guard = Guard()
    with pytest.raises(RuntimeError, match="diagnostic-only"):
        engine.tick()
    assert touched["snapshot"] is False


def test_cancel_by_prefix_requires_stable_absence_even_after_cancel_exception() -> None:
    engine, execution, logger, _, _ = make_engine(remove_on_cancel=False)
    with patch("live_trading.engine.time.sleep", return_value=None):
        assert engine._cancel_orders_by_prefix(
            "BTC", "wkg-sl-", attempts=2, stable_absent=1, delay=0
        ) is False
    assert any(kind == "cancel_unconfirmed" for kind, _ in logger.events)
