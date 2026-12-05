from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pandas as pd

from live_trading.engine import GridLeg, LiveEngine, TrendLeg
from live_trading.historical_data import HistoricalDataProvider
from live_trading.instance_lock import InstanceLock
from live_trading.signals import trend_signals
from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL


UTC = timezone.utc


class NullLog:
    def event(self, *args, **kwargs):
        return None

    def error(self, *args, **kwargs):
        return None


def bare_engine(now: datetime) -> LiveEngine:
    engine = object.__new__(LiveEngine)
    engine._now = lambda: now
    engine.logger = NullLog()
    engine.notifier = NullLog()
    engine.grid_leg = None
    engine.trend_leg = None
    engine.grid_signal_cache = {"BTC": {}, "ETH": {}, "SOL": {}}
    engine.trend_signal_cache = {}
    engine.pending_decisions = {}
    engine.last_monitor = {}
    engine.last_trend_stop_utc = {}
    engine.last_grid_stop = {}
    engine.account_safety_latched = False
    engine.account_safety_reason = ""
    engine.dry_run = False
    engine.persist_state = False
    return engine


def grid_leg(now: datetime, *, end: datetime, rng72: float = 0.04) -> GridLeg:
    return GridLeg(
        coin="ETH",
        anchor=100.0,
        width=0.04,
        levels=10,
        notional=1200.0,
        started_at=now - timedelta(hours=8),
        scheduled_end_at=end,
        grid=SimpleNamespace(levels=[98.0, 100.0, 102.0]),
        size_base=1.0,
        rng72=rng72,
        min_hours=8,
        range_mult=1.25,
        er_max=0.70,
    )


class StrategySemanticsTests(unittest.TestCase):
    def test_hold_is_not_a_d5_exit(self) -> None:
        idx = pd.date_range("2025-01-01", periods=210, freq="1D", tz="UTC")
        close = [100.0 + i for i in range(209)] + [307.0]
        frame = pd.DataFrame(
            {
                "ts_utc": idx,
                "open": close,
                "high": [x + 1 for x in close],
                "low": [x - 1 for x in close],
                "close": close,
            }
        )
        snap = {
            coin: {"klines_1d": frame.copy()}
            for coin in ("BTC", "ETH", "SOL")
        }
        result = trend_signals(snap)["BTC"]
        self.assertEqual(result["signal"], "hold")
        self.assertFalse(result["exit_long"])
        self.assertFalse(result["exit_short"])

    def test_direction_specific_exit(self) -> None:
        leg_long = TrendLeg("BTC", SIDE_BUY, 1.0, 100.0, 90.0, 400.0, datetime.now(UTC))
        leg_short = TrendLeg("BTC", SIDE_SELL, 1.0, 100.0, 110.0, 400.0, datetime.now(UTC))
        signal = {"exit_long": True, "exit_short": False, "signal": "hold"}
        self.assertTrue(LiveEngine._trend_should_exit(leg_long, signal))
        self.assertFalse(LiveEngine._trend_should_exit(leg_short, signal))

    def test_min_hours_is_earliest_check_not_forced_exit(self) -> None:
        now = datetime(2026, 1, 1, 8, tzinfo=UTC)
        engine = bare_engine(now)
        engine.grid_leg = grid_leg(now, end=now + timedelta(days=2))
        minute = pd.DataFrame(
            [{"ts_utc": now, "open": 100, "high": 100.1, "low": 99.9, "close": 100}]
        )
        hourly = pd.DataFrame(
            [
                {
                    "ts_utc": now - timedelta(hours=8) + timedelta(hours=i),
                    "open": 100,
                    "high": 100.2,
                    "low": 99.8,
                    "close": 100 + (0.01 if i % 2 else 0),
                }
                for i in range(9)
            ]
        )
        engine._risk_bars = lambda coin: minute
        engine.guard = SimpleNamespace(fetch_closed_klines=lambda *args, **kwargs: hourly)
        engine.config = SimpleNamespace(symbols={"ETH": {"binance_symbol": "ETHUSDT"}})
        stopped: list[str] = []
        engine._stop_grid = stopped.append
        engine._check_grid_risk()
        self.assertEqual(stopped, [])

    def test_low_frequency_loop_closes_expired_grid(self) -> None:
        now = datetime(2026, 1, 4, tzinfo=UTC)
        engine = bare_engine(now)
        engine.grid_leg = grid_leg(now, end=now - timedelta(seconds=1))
        engine._evaluate_due_events = lambda: None
        engine._monitor_once = lambda: {}
        engine._save_state = lambda: None
        stopped: list[str] = []

        def stop(reason: str) -> None:
            stopped.append(reason)
            engine.grid_leg = None

        engine._stop_grid = stop
        engine.low_freq_tick()
        self.assertEqual(stopped, ["session_end"])

    def test_disaster_stop_blocks_same_session_reentry(self) -> None:
        now = datetime(2026, 1, 21, tzinfo=UTC)
        engine = bare_engine(now)
        leg = grid_leg(now, end=datetime(2026, 1, 26, tzinfo=UTC))
        leg.coin = "BTC"
        engine.grid_leg = leg
        engine.grid_signal_cache["BTC"] = {
            "deploy": True,
            "scheduled_utc": datetime(2026, 1, 19, tzinfo=UTC).isoformat(),
        }
        engine.config = SimpleNamespace(
            symbols={
                "BTC": {
                    "grid": {
                        "stop_cooldown_weeks": 1,
                        "stop_distance_recover": 0.05,
                    }
                }
            }
        )
        engine.execution = SimpleNamespace(
            clients={"BTC": SimpleNamespace(get_ticker=lambda: {"mid": 90.0})}
        )
        engine._cancel_all = lambda coin, *args: True
        engine._flatten = lambda coin: True
        engine._stop_grid("disaster_stop", stop_price=90.0)
        self.assertFalse(engine.grid_signal_cache["BTC"]["deploy"])
        self.assertIn("BTC", engine.last_grid_stop)
        engine._start_grid("BTC", {"deploy": True, "width": 0.04})
        self.assertIsNone(engine.grid_leg)
        self.assertEqual(engine.grid_signal_cache["BTC"]["reason"], "stop_cooldown")

    def test_stale_grid_signal_does_not_preempt_trend(self) -> None:
        now = datetime(2026, 6, 24, 18, tzinfo=UTC)
        engine = bare_engine(now)
        engine.config = SimpleNamespace(raw={})
        engine.trend_leg = TrendLeg(
            "BTC", SIDE_SELL, 0.01, 80000.0, 82000.0, 400.0, now - timedelta(days=1)
        )
        signal = {
            "deploy": True,
            "width": 0.04,
            "scheduled_utc": (now - timedelta(hours=2)).isoformat(),
        }
        engine.grid_signal_cache["ETH"] = dict(signal)
        stopped: list[str] = []
        engine._stop_trend = stopped.append
        engine._start_grid("ETH", signal)
        self.assertEqual(stopped, [])
        self.assertIsNotNone(engine.trend_leg)
        self.assertFalse(engine.grid_signal_cache["ETH"]["deploy"])
        self.assertEqual(engine.grid_signal_cache["ETH"]["reason"], "stale_grid_signal")

    def test_grid_signal_within_one_hour_is_still_fresh(self) -> None:
        now = datetime(2026, 6, 24, 18, tzinfo=UTC)
        engine = bare_engine(now)
        engine.config = SimpleNamespace(raw={})
        signal = {
            "deploy": True,
            "scheduled_utc": (now - timedelta(minutes=30)).isoformat(),
        }
        self.assertTrue(engine._grid_signal_is_fresh(signal))

    def test_unconstructable_grid_skips_before_trend_preemption(self) -> None:
        now = datetime(2026, 6, 24, 18, tzinfo=UTC)
        engine = bare_engine(now)
        events: list[tuple[str, dict]] = []
        engine.logger = SimpleNamespace(
            event=lambda name, **kwargs: events.append((name, kwargs)),
            error=lambda *args, **kwargs: None,
        )
        engine.trend_leg = TrendLeg(
            "BTC", SIDE_SELL, 0.01, 80000.0, 82000.0, 400.0, now - timedelta(days=1)
        )
        engine.config = SimpleNamespace(
            raw={"risk_budget": {}},
            symbols={"SOL": {"grid": {"levels": 10}}},
            capital_total_usd=400.0,
            leverage=3,
        )
        engine.execution = SimpleNamespace(
            clients={"SOL": SimpleNamespace(get_ticker=lambda: {"mid": 20.0})},
            states={"SOL": SimpleNamespace(symbol_info={"tickSize": 1.0})},
        )
        engine._stop_trend = Mock()
        signal = {
            "deploy": True,
            "width": 0.01,
            "rng72": 0.01,
            "scheduled_utc": now.isoformat(),
        }

        engine._start_grid("SOL", signal)

        self.assertIsNotNone(engine.trend_leg)
        self.assertIsNone(engine.grid_leg)
        engine._stop_trend.assert_not_called()
        self.assertEqual(engine.grid_signal_cache["SOL"]["deploy"], False)
        self.assertEqual(
            engine.grid_signal_cache["SOL"]["reason"],
            "grid_unconstructable_after_tick_quantization",
        )
        self.assertEqual([name for name, _ in events], ["grid_skip"])
        self.assertEqual(events[0][1]["anchor"], 20.0)
        self.assertEqual(events[0][1]["width"], 0.01)
        self.assertEqual(events[0][1]["levels"], 10)
        self.assertEqual(events[0][1]["tick_size"], 1.0)
        self.assertEqual(events[0][1]["scheduled_utc"], now.isoformat())

    def test_constructable_grid_preserves_trend_preemption(self) -> None:
        now = datetime(2026, 6, 24, 18, tzinfo=UTC)
        engine = bare_engine(now)
        engine.trend_leg = TrendLeg(
            "BTC", SIDE_SELL, 0.01, 80000.0, 82000.0, 400.0, now - timedelta(days=1)
        )
        engine.config = SimpleNamespace(
            raw={"risk_budget": {}},
            symbols={
                "SOL": {
                    "grid": {"levels": 10, "lock_levels": 6, "disaster_stop": 0.06}
                }
            },
            capital_total_usd=400.0,
            leverage=3,
        )
        engine.execution = SimpleNamespace(
            clients={"SOL": SimpleNamespace(get_ticker=lambda: {"mid": 20.0})},
            states={"SOL": SimpleNamespace(symbol_info={"tickSize": 0.01})},
            get_positions=lambda: {"BTC": None, "SOL": None},
            get_open_orders=lambda: {"BTC": [], "SOL": []},
            get_open_orders_for=lambda coin: [],
            available_margin=lambda coin=None: 400.0,
        )
        engine._reconcile_grid = Mock()
        stopped: list[str] = []

        def stop_trend(reason: str) -> None:
            stopped.append(reason)
            engine.trend_leg = None

        engine._stop_trend = stop_trend
        engine._start_grid(
            "SOL",
            {
                "deploy": True,
                "width": 0.10,
                "rng72": 0.10,
                "scheduled_utc": now.isoformat(),
            },
        )

        self.assertEqual(stopped, ["grid_signal_priority"])
        self.assertIsNone(engine.trend_leg)
        self.assertIsNotNone(engine.grid_leg)
        self.assertGreaterEqual(engine.grid_leg.grid.count, 3)
        engine._reconcile_grid.assert_called_once_with(initial=True)

    def test_post_preemption_entry_safety_recheck_blocks_residual_order(self) -> None:
        now = datetime(2026, 6, 24, 18, tzinfo=UTC)
        engine = bare_engine(now)
        events: list[tuple[str, dict]] = []
        engine.logger = SimpleNamespace(
            event=lambda name, **kwargs: events.append((name, kwargs)),
            error=lambda *args, **kwargs: None,
        )
        engine.trend_leg = TrendLeg(
            "BTC", SIDE_SELL, 0.01, 80000.0, 82000.0, 400.0, now - timedelta(days=1)
        )
        engine.config = SimpleNamespace(
            raw={"risk_budget": {}},
            symbols={
                "SOL": {
                    "grid": {"levels": 10, "lock_levels": 6, "disaster_stop": 0.06}
                }
            },
            capital_total_usd=400.0,
            leverage=3,
        )
        engine.execution = SimpleNamespace(
            clients={"SOL": SimpleNamespace(get_ticker=lambda: {"mid": 20.0})},
            states={"SOL": SimpleNamespace(symbol_info={"tickSize": 0.01})},
            get_positions=lambda: {"BTC": None, "SOL": None},
            get_open_orders=lambda: {
                "BTC": [{"orderID": "stale-protective-stop"}],
                "SOL": [],
            },
            get_open_orders_for=lambda coin: [],
            available_margin=lambda coin=None: 400.0,
        )
        engine._reconcile_grid = Mock()

        def stop_trend(reason: str) -> None:
            self.assertEqual(reason, "grid_signal_priority")
            engine.trend_leg = None

        engine._stop_trend = stop_trend
        engine._start_grid(
            "SOL",
            {
                "deploy": True,
                "width": 0.10,
                "rng72": 0.10,
                "scheduled_utc": now.isoformat(),
            },
        )

        self.assertIsNone(engine.trend_leg)
        self.assertIsNone(engine.grid_leg)
        self.assertTrue(engine.account_safety_latched)
        self.assertIn("unknown_orders=['BTC']", engine.account_safety_reason)
        self.assertEqual(
            [
                (name, payload.get("reason"))
                for name, payload in events
                if name == "entry_blocked"
            ],
            [("entry_blocked", "unmanaged_exchange_state")],
        )
        engine._reconcile_grid.assert_not_called()


class ReliabilityTests(unittest.TestCase):
    def test_failed_decision_stays_pending_then_retries(self) -> None:
        now = datetime(2026, 1, 5, 0, 1, tzinfo=UTC)
        engine = bare_engine(now)
        engine.last_eval_utc = now
        engine.pending_decisions = {
            "grid:BTC": {
                "kind": "grid",
                "coin": "BTC",
                "scheduled_utc": now.isoformat(),
            }
        }

        class Guard:
            ready = False

            def minimal_snapshot_for_event(self, kind, coin, **_kwargs):
                # The engine passes the computed ETH semantic depth (F08); this
                # double cares only about the data status.
                return {
                    "data_status": {
                        "status": "OK" if self.ready else "STALE",
                        "stale": [] if self.ready else ["BTC.price_1h"],
                        "missing": [],
                    }
                }

        engine.guard = Guard()
        engine._evaluate_due_events()
        self.assertIn("grid:BTC", engine.pending_decisions)
        engine.guard.ready = True
        with patch("live_trading.engine.btc_signal", return_value={"deploy": True}):
            engine._evaluate_due_events()
        self.assertNotIn("grid:BTC", engine.pending_decisions)
        self.assertTrue(engine.grid_signal_cache["BTC"]["deploy"])

    def test_stop_fallback_ignores_pre_entry_low(self) -> None:
        now = datetime(2026, 1, 2, tzinfo=UTC)
        engine = bare_engine(now)
        engine.trend_leg = TrendLeg(
            "BTC", SIDE_BUY, 1.0, 100.0, 90.0, 400.0, now - timedelta(minutes=2)
        )

        class BadClient:
            def get_ticker(self):
                raise RuntimeError("ticker down")

        class BadExecution:
            clients = {"BTC": BadClient()}

            def get_positions(self):
                raise RuntimeError("positions down")

        engine.execution = BadExecution()
        engine._risk_bars = lambda coin: pd.DataFrame(
            [
                {"ts_utc": now - timedelta(hours=1), "high": 100, "low": 80},
                {"ts_utc": now - timedelta(minutes=1), "high": 101, "low": 95},
            ]
        )
        stopped: list[str] = []
        engine._stop_trend = stopped.append
        engine._check_trend_risk()
        self.assertEqual(stopped, [])

    def test_stop_placement_failure_emergency_flattens(self) -> None:
        now = datetime(2026, 1, 2, tzinfo=UTC)
        engine = bare_engine(now)
        engine.config = SimpleNamespace(
            raw={"trend_leg": {"risk": {"risk_per_trade": 0.01, "stop_atr_mult": 2.0}}},
            symbols={"BTC": {}},
        )

        class Client:
            def get_ticker(self):
                return {"last": 100.0}

            def place_market_order(self, **kwargs):
                return {"ok": True}

        class Execution:
            clients = {"BTC": Client()}
            states = {"BTC": SimpleNamespace(symbol_id=1, client=Client())}
            flattened = False

            def get_positions(self):
                return {"BTC": None}

            def get_open_orders(self):
                return {"BTC": []}

            def get_open_orders_for(self, coin):
                return []

            def available_margin(self, coin=None):
                return 400.0

            def place_stop_loss(self, *args, **kwargs):
                raise RuntimeError("stop rejected")

            def place_market_entry(self, coin, side, quantity, cl_ord_id):
                return SimpleNamespace(
                    quantity=quantity,
                    average_price=100.0,
                )

            def reconcile_market_entry(self, coin, side, cl_ord_id):
                return None

            def flatten_position(self, coin):
                self.flattened = True
                return True

        engine.execution = Execution()
        with self.assertRaises(RuntimeError):
            engine._start_trend("BTC", {"signal": "long", "atr": 2.0})
        self.assertTrue(engine.execution.flattened)
        self.assertIsNone(engine.trend_leg)

    def test_unmanaged_position_latches_and_blocks_entry(self) -> None:
        now = datetime(2026, 1, 2, tzinfo=UTC)
        engine = bare_engine(now)
        engine.execution = SimpleNamespace(
            get_positions=lambda: {"BTC": None, "ETH": {"quantity": 1.0}},
            get_open_orders=lambda: {"BTC": [], "ETH": []},
        )
        self.assertFalse(engine._entry_is_safe())
        self.assertTrue(engine.account_safety_latched)
        self.assertIn("ETH", engine.account_safety_reason)

    def test_failed_grid_close_keeps_leg(self) -> None:
        now = datetime(2026, 1, 2, tzinfo=UTC)
        engine = bare_engine(now)
        engine.grid_leg = grid_leg(now, end=now + timedelta(days=1))
        engine._cancel_all = lambda coin, *args: True
        engine._flatten = lambda coin: False
        engine._stop_grid("early_stop")
        self.assertIsNotNone(engine.grid_leg)
        self.assertTrue(engine.account_safety_latched)
        self.assertFalse(engine.grid_signal_cache["ETH"]["deploy"])

    def test_early_stop_does_not_reopen_in_same_tick(self) -> None:
        now = datetime(2026, 1, 2, tzinfo=UTC)
        engine = bare_engine(now)
        engine.grid_leg = grid_leg(now, end=now + timedelta(days=1))
        engine.grid_signal_cache["ETH"] = {"deploy": True, "scheduled_utc": now.isoformat()}
        engine._evaluate_due_events = lambda: None
        engine._monitor_once = lambda: {}
        engine._reconcile_grid = lambda: None
        engine._save_state = lambda: None
        engine._cancel_all = lambda coin, *args: True
        engine._flatten = lambda coin: True
        engine._check_risk = lambda: engine._stop_grid("early_stop")
        starts: list[str] = []
        engine._start_grid = lambda coin, signal: starts.append(coin)
        engine.low_freq_tick()
        self.assertEqual(starts, [])
        self.assertFalse(engine.grid_signal_cache["ETH"]["deploy"])

    def test_historical_risk_bar_is_visible_only_after_close(self) -> None:
        provider = object.__new__(HistoricalDataProvider)
        opened = pd.Timestamp("2026-01-01T00:00:00Z")
        frame = pd.DataFrame(
            [{"open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10,
              "close_time": opened + pd.Timedelta(minutes=1)}],
            index=pd.DatetimeIndex([opened]),
        )
        provider.klines = {"BTC": {"1m": frame}}
        self.assertIsNone(provider.risk_bar("BTC", opened.to_pydatetime()))
        self.assertIsNotNone(
            provider.risk_bar("BTC", (opened + pd.Timedelta(minutes=1)).to_pydatetime())
        )


class InstanceLockTests(unittest.TestCase):
    def test_second_instance_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first = InstanceLock("test")
            second = InstanceLock("test")
            first.path = second.path = first.path.__class__(tmp) / "test.lock"
            first.acquire()
            try:
                with self.assertRaises(RuntimeError):
                    second.acquire()
            finally:
                first.release()


if __name__ == "__main__":
    unittest.main()
