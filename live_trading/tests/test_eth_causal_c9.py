from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd

from live_trading.engine import GridLeg, LiveEngine


UTC = timezone.utc


class NullLog:
    def event(self, *args, **kwargs):
        return None

    def error(self, *args, **kwargs):
        return None


def make_engine(hourly: pd.DataFrame) -> tuple[LiveEngine, datetime]:
    now = datetime(2026, 8, 28, 8, tzinfo=UTC)
    started = now - timedelta(hours=8)
    engine = object.__new__(LiveEngine)
    engine._now = lambda: now
    engine.grid_leg = GridLeg(
        coin="ETH",
        anchor=100.0,
        width=0.08,
        levels=10,
        notional=1200.0,
        started_at=started,
        scheduled_end_at=now + timedelta(days=2),
        grid=SimpleNamespace(levels=[96.0, 100.0, 104.0]),
        size_base=1.0,
        rng72=0.10,
        min_hours=8,
        range_mult=1.25,
        er_max=0.70,
        disaster_stop=0.06,
        lock_levels=6,
    )
    engine.trend_leg = None
    engine.logger = NullLog()
    engine._risk_bars = lambda _coin: pd.DataFrame(
        [{"ts_utc": now, "close": 100.0}]
    )
    engine.guard = SimpleNamespace(
        fetch_closed_klines=Mock(return_value=hourly)
    )
    engine.config = SimpleNamespace(
        symbols={"ETH": {"binance_symbol": "ETHUSDT"}}
    )
    engine._stop_grid = Mock()
    return engine, now


class EthCausalC9EarlyStopTests(unittest.TestCase):
    def test_eth_range_uses_anchor_denominator(self) -> None:
        hourly = pd.DataFrame(
            [
                  {"ts_utc": datetime(2026, 8, 28, 0, tzinfo=UTC), "high": 113.0, "low": 100.0, "close": 110.0},
                  {"ts_utc": datetime(2026, 8, 28, 8, tzinfo=UTC), "high": 100.0, "low": 100.0, "close": 110.0},
            ]
        )
        engine, _ = make_engine(hourly)
        engine._check_grid_risk()
        engine._stop_grid.assert_called_once_with("early_stop")

    def test_eth_range_equal_threshold_does_not_trigger(self) -> None:
        hourly = pd.DataFrame(
            [
                {"ts_utc": datetime(2026, 8, 28, 0, tzinfo=UTC), "high": 112.5, "low": 100.0, "close": 100.0},
                {"ts_utc": datetime(2026, 8, 28, 8, tzinfo=UTC), "high": 100.0, "low": 100.0, "close": 100.0},
            ]
        )
        engine, _ = make_engine(hourly)
        engine._check_grid_risk()
        engine._stop_grid.assert_not_called()

    def test_eth_range_just_above_threshold_triggers(self) -> None:
        hourly = pd.DataFrame(
            [
                {"ts_utc": datetime(2026, 8, 28, 0, tzinfo=UTC), "high": 112.51, "low": 100.0, "close": 100.0},
                {"ts_utc": datetime(2026, 8, 28, 8, tzinfo=UTC), "high": 100.0, "low": 100.0, "close": 100.0},
            ]
        )
        engine, _ = make_engine(hourly)
        engine._check_grid_risk()
        engine._stop_grid.assert_called_once_with("early_stop")

    def test_eth_er_can_trigger_independently(self) -> None:
        hourly = pd.DataFrame(
            [
                {"ts_utc": datetime(2026, 8, 28, 0, tzinfo=UTC), "high": 100.0, "low": 100.0, "close": 100.0},
                {"ts_utc": datetime(2026, 8, 28, 8, tzinfo=UTC), "high": 100.0, "low": 100.0, "close": 110.0},
            ]
        )
        engine, _ = make_engine(hourly)
        engine._check_grid_risk()
        engine._stop_grid.assert_called_once_with("early_stop")

    def test_eth_ignores_future_hour(self) -> None:
        now = datetime(2026, 8, 28, 8, tzinfo=UTC)
        started = now - timedelta(hours=8)
        hourly = pd.DataFrame(
            [
                {"ts_utc": started, "high": 100.0, "low": 100.0, "close": 100.0},
                {"ts_utc": now + timedelta(hours=1), "high": 200.0, "low": 100.0, "close": 100.0},
            ]
        )
        engine, _ = make_engine(hourly)

        def fetch_closed(*args, before=None, **kwargs):
            self.assertEqual(before, now)
            return hourly[hourly["ts_utc"] <= before].copy()

        engine.guard.fetch_closed_klines.side_effect = fetch_closed
        engine._check_grid_risk()
        engine._stop_grid.assert_not_called()


if __name__ == "__main__":
    unittest.main()
