from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pandas as pd

from live_trading import engine as engine_module
from live_trading.engine import LiveEngine, _execution_total_width
from live_trading.signals import btc_signal


UTC = timezone.utc


class CaptureLog:
    def __init__(self) -> None:
        self.events: list[tuple[tuple, dict]] = []

    def event(self, *args, **kwargs) -> None:
        self.events.append((args, kwargs))

    def error(self, *args, **kwargs) -> None:
        return None


def make_engine(coin: str) -> LiveEngine:
    now = datetime(2026, 8, 28, tzinfo=UTC)
    engine = object.__new__(LiveEngine)
    engine._now = lambda: now
    engine.grid_leg = None
    engine.trend_leg = None
    engine.grid_signal_cache = {"BTC": {}, "ETH": {}, "SOL": {}}
    engine.trend_signal_cache = {}
    engine.last_trend_stop_utc = {}
    engine.last_grid_stop = {}
    engine.account_safety_latched = False
    engine.account_safety_reason = ""
    engine.dry_run = True
    engine.persist_state = False
    engine.logger = CaptureLog()
    engine.notifier = CaptureLog()
    engine._grid_signal_is_fresh = lambda signal: True
    engine._entry_is_safe = lambda: True
    engine.available_margin = lambda: 400.0
    engine.notional_for_pool = lambda: 1200.0
    engine._risk_budget_config = lambda: {}
    engine._grid_session_end = lambda _coin, _signal: now + timedelta(days=3)
    engine._reconcile_grid = lambda initial=False: None

    class Client:
        def get_ticker(self):
            return {"mid": 100.0}

    engine.execution = SimpleNamespace(
        clients={coin: Client()},
        states={coin: SimpleNamespace(symbol_info={"tickSize": 0.01})},
        get_positions=lambda: {coin: None},
    )
    engine.config = SimpleNamespace(
        raw={"risk_budget": {}},
        symbols={
            coin: {
                "grid": {
                    "levels": 10,
                    "lock_levels": 6,
                    "disaster_stop": 0.06,
                }
            }
        },
        capital_total_usd=400.0,
        leverage=3,
    )
    return engine


class BtcWidthSemanticsTests(unittest.TestCase):
    def test_btc_execution_width_geometry_risk_and_disaster_boundary(self) -> None:
        engine = make_engine("BTC")
        signal = {
            "deploy": True,
            "rng72": 0.04,
            "pw_er": 0.20,
            "width": 0.04,
            "research_half_width_pct": 0.04,
        }

        with patch.object(
            engine_module,
            "grid_position_budget",
            wraps=engine_module.grid_position_budget,
        ) as budget:
            engine._start_grid("BTC", signal)

        self.assertIsNotNone(engine.grid_leg)
        leg = engine.grid_leg
        assert leg is not None
        self.assertAlmostEqual(leg.width, 0.08)
        self.assertAlmostEqual(leg.grid.lower, 96.0)
        self.assertAlmostEqual(leg.grid.upper, 104.0)
        self.assertAlmostEqual(budget.call_args.kwargs["width"], 0.08)

        disaster_lower = leg.anchor * (1.0 - leg.width / 2.0) * (1.0 - leg.disaster_stop)
        disaster_upper = leg.anchor * (1.0 + leg.width / 2.0) * (1.0 + leg.disaster_stop)
        self.assertAlmostEqual(disaster_lower, 96.0 * 0.94)
        self.assertAlmostEqual(disaster_upper, 104.0 * 1.06)
        self.assertNotAlmostEqual(disaster_lower, 98.0 * 0.94)
        self.assertNotAlmostEqual(disaster_upper, 102.0 * 1.06)

        engine._risk_bars = lambda _coin: pd.DataFrame(
            [{"ts_utc": engine._now(), "close": 90.50}]
        )
        engine._stop_grid = Mock()
        engine._check_grid_risk()
        engine._stop_grid.assert_not_called()

        engine._risk_bars = lambda _coin: pd.DataFrame(
            [{"ts_utc": engine._now(), "close": 90.23}]
        )
        engine._check_grid_risk()
        engine._stop_grid.assert_called_once_with(
            "disaster_stop",
            stop_price=90.23,
        )

    def test_btc_legacy_signal_without_explicit_half_width_is_compatible(self) -> None:
        self.assertAlmostEqual(
            _execution_total_width("BTC", {"width": 0.04}, 0.04),
            0.08,
        )
        self.assertAlmostEqual(
            _execution_total_width(
                "BTC",
                {"width": 0.90, "research_half_width_pct": 0.04},
                0.04,
            ),
            0.08,
        )
        self.assertAlmostEqual(
            _execution_total_width("ETH", {"width": 0.04}, 0.04),
            0.08,
        )

    def test_eth_and_sol_width_remain_total_width(self) -> None:
        for coin in ("ETH", "SOL"):
            with self.subTest(coin=coin):
                engine = make_engine(coin)
                signal = {"deploy": True, "rng72": 0.04, "width": 0.04}
                if coin == "ETH":
                    signal["research_half_width_pct"] = 0.04
                engine._start_grid(
                    coin,
                    signal,
                )
                self.assertIsNotNone(engine.grid_leg)
                leg = engine.grid_leg
                assert leg is not None
                expected_width = 0.08 if coin == "ETH" else 0.04
                expected_lower = 96.0 if coin == "ETH" else 98.0
                expected_upper = 104.0 if coin == "ETH" else 102.0
                self.assertAlmostEqual(leg.width, expected_width)
                self.assertAlmostEqual(leg.grid.lower, expected_lower)
                self.assertAlmostEqual(leg.grid.upper, expected_upper)

    def test_eth_execution_width_is_used_for_risk_budget(self) -> None:
        engine = make_engine("ETH")
        with patch.object(
            engine_module,
            "grid_position_budget",
            wraps=engine_module.grid_position_budget,
        ) as budget:
            engine._start_grid(
                "ETH",
                {
                    "deploy": True,
                    "rng72": 0.04,
                    "width": 0.04,
                    "research_half_width_pct": 0.04,
                },
            )
        self.assertAlmostEqual(budget.call_args.kwargs["width"], 0.08)

    def test_btc_signal_keeps_existing_values_and_exposes_half_width(self) -> None:
        idx = pd.date_range("2026-01-01", periods=73, freq="1h", tz="UTC")
        h1 = pd.DataFrame(
            {
                "open": 100.0,
                "high": 102.0,
                "low": 98.0,
                "close": 100.0,
            },
            index=idx,
        )
        snap = {
            "BTC": {"klines_1h": h1},
            "decision_time": idx[-1] + pd.Timedelta(hours=1),
        }
        with patch("live_trading.signals._prior_cn_week_er", return_value=0.20):
            result = btc_signal(snap)

        self.assertEqual(
            {
                "deploy": result["deploy"],
                "rng72": result["rng72"],
                "pw_er": result["pw_er"],
                "width": result["width"],
            },
            {"deploy": True, "rng72": 0.04, "pw_er": 0.20, "width": 0.04},
        )
        self.assertAlmostEqual(result["research_half_width_pct"], 0.04)


if __name__ == "__main__":
    unittest.main()
