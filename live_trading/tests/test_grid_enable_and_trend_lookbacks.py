"""The two production-surface switches: a per-coin grid enable, and trend lookbacks that apply.

Both cover the same defect class: a setting that exists in the configuration and does nothing. The four
`trend_leg.entry_exit.*` keys were read by NO code while `trend_signals` hardcoded 20 / 5 / 200
(measured by `E43-trend-stop/key_audit.py`: 0 config reads for all four), and there was no way to switch
a coin's grid off at all -- the E41 arms expressed that only as a replay flag, `--disable-grid SOL`.

The tests are written so that they fail if the wiring is removed rather than only if it raises: the
default-path test recomputes the indicator from the raw frame, the lookback tests use frames where the
channels genuinely differ, and the switch tests assert the deployable-signal set and the absence of a
trend preemption.
"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd

from live_trading.engine import LiveEngine, TrendLeg
from live_trading.signals import DEFAULT_TREND_LOOKBACKS, TrendLookbacks, trend_signals
from weekend_grid_bot.sodex_client import SIDE_BUY

UTC = timezone.utc
NOW = datetime(2026, 1, 5, 0, 1, tzinfo=UTC)
COINS = ("BTC", "ETH", "SOL")
START = datetime(2025, 1, 1, tzinfo=UTC)


class NullLog:
    def event(self, *args, **kwargs):
        return None

    def error(self, *args, **kwargs):
        return None


def _frame(closes: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts_utc": [START + timedelta(days=i) for i in range(len(closes))],
            "open": closes,
            "high": [c + 1.0 for c in closes],
            "low": [c - 1.0 for c in closes],
            "close": closes,
        }
    )


def daily_frame(rows: int = 300, *, rising: bool = True, step: float = 1.0) -> pd.DataFrame:
    sign = 1.0 if rising else -1.0
    return _frame([1000.0 + sign * step * i for i in range(rows)])


def spike_frame(rows: int = 300) -> pd.DataFrame:
    """The final bar pops above the 3- and 5-day highs, below the 20- and 250-day highs.

    A second, higher spike ten bars back is what makes the long channels differ from the short ones.
    """
    closes = [900.0 + i for i in range(100)]          # 900 -> 999
    closes.append(2000.0)                             # the old spike: only long channels see it
    closes.extend([1240.0] * (rows - 101))
    closes[-10] = 1260.0                              # recent spike: visible to 20/definitely 250
    closes[-1] = 1250.0                               # the pop
    return _frame(closes)


def rally_below_ma_frame(rows: int = 300) -> pd.DataFrame:
    """A rally that breaks the 20-day high while still below the 200-day average."""
    closes = [1000.0 - 2.0 * i for i in range(270)]   # 1000 -> 462
    closes.extend([470.0] * (rows - 271))
    closes.append(520.0)                              # above the 20-day high, below the 200-day mean
    return _frame(closes)


def snapshot(frame: pd.DataFrame) -> dict:
    return {coin: {"klines_1d": frame.copy()} for coin in COINS}


def engine(config: object | None = None) -> LiveEngine:
    eng = object.__new__(LiveEngine)
    eng._now = lambda: NOW
    eng.logger = NullLog()
    eng.notifier = NullLog()
    eng.grid_leg = None
    eng.trend_leg = None
    eng.grid_signal_cache = {coin: {} for coin in COINS}
    eng.trend_signal_cache = {}
    eng.pending_decisions = {}
    eng.last_grid_stop = {}
    eng.dry_run = True
    eng.persist_state = False
    if config is not None:
        eng.config = config
    return eng


def config_with(*, sol_enabled: bool | None = None, entry_exit: dict | None = None) -> SimpleNamespace:
    symbols = {coin: {"grid": {}} for coin in COINS}
    if sol_enabled is not None:
        symbols["SOL"]["grid"]["enabled"] = sol_enabled
    raw: dict = {"symbols": symbols, "trend_leg": {"entry_exit": entry_exit or {}}}
    return SimpleNamespace(symbols=symbols, raw=raw)


class TrendLookbackDefaultsTest(unittest.TestCase):
    """The defaults must reproduce the previous hardcoded 20 / 5 / 200 exactly."""

    def test_defaults_recompute_identically_from_the_frame(self) -> None:
        frame = daily_frame(300)
        out = trend_signals(snapshot(frame))["BTC"]
        d = frame.set_index("ts_utc")
        close, high, low = d["close"], d["high"], d["low"]
        prev = close.shift(1)
        tr = pd.concat([high - low, (high - prev).abs(), (low - prev).abs()], axis=1).max(axis=1)
        atr = tr.ewm(alpha=1 / 14, adjust=False).mean()
        hh20 = high.rolling(20).max().shift(1)
        ll20 = low.rolling(20).min().shift(1)
        hh5 = high.rolling(5).max().shift(1)
        ll5 = low.rolling(5).min().shift(1)
        ma200 = close.rolling(200).mean().shift(1)
        last = float(close.iloc[-1])
        self.assertEqual(out["entry_donchian"], hh20.iloc[-1])
        self.assertEqual(out["entry_donchian_short"], ll20.iloc[-1])
        self.assertEqual(out["exit_donchian_long"], ll5.iloc[-1])
        self.assertEqual(out["exit_donchian_short"], hh5.iloc[-1])
        self.assertEqual(out["atr"], atr.iloc[-1])
        self.assertEqual(out["exit_long"], bool(last < ll5.iloc[-1]))
        self.assertEqual(out["exit_short"], bool(last > hh5.iloc[-1]))
        expected = "long" if last > hh20.iloc[-1] and last > ma200.iloc[-1] else "hold"
        self.assertEqual(out["signal"], expected)

    def test_the_default_object_is_the_frozen_triple(self) -> None:
        self.assertEqual(
            (DEFAULT_TREND_LOOKBACKS.entry, DEFAULT_TREND_LOOKBACKS.exit,
             DEFAULT_TREND_LOOKBACKS.ma_filter, DEFAULT_TREND_LOOKBACKS.long_only),
            (20, 5, 200, False),
        )

    def test_the_history_guard_moves_with_the_lookbacks(self) -> None:
        """`len(d) < 205` became `len(d) < max(entry, exit, ma_filter, 1) + 5`."""
        short = TrendLookbacks(entry=20, exit=5, ma_filter=20)   # need = 25
        self.assertEqual(trend_signals(snapshot(daily_frame(204)))["BTC"]["reason"], "insufficient_data")
        self.assertNotIn("reason", trend_signals(snapshot(daily_frame(205)))["BTC"])
        self.assertEqual(
            trend_signals(snapshot(daily_frame(24)), short)["BTC"]["reason"], "insufficient_data"
        )
        self.assertNotIn("reason", trend_signals(snapshot(daily_frame(25)), short)["BTC"])

    def test_a_shorter_entry_channel_sees_a_breakout_the_longer_one_misses(self) -> None:
        frame = spike_frame()
        snap = snapshot(frame)
        short = trend_signals(snap, TrendLookbacks(entry=3, exit=1, ma_filter=0))["BTC"]
        long_channel = trend_signals(snap, TrendLookbacks(entry=20, exit=5, ma_filter=0))["BTC"]
        wide_exit = trend_signals(snap, TrendLookbacks(entry=20, exit=20, ma_filter=0))["BTC"]
        self.assertEqual(short["signal"], "long")
        self.assertNotEqual(long_channel["signal"], "long")
        self.assertNotEqual(short["entry_donchian"], long_channel["entry_donchian"])
        self.assertEqual(short["entry_donchian"], frame["high"].iloc[-4:-1].max())
        self.assertEqual(long_channel["entry_donchian"], frame["high"].iloc[-21:-1].max())
        # The exit channel is wired too: a 20-day exit window sees the recent spike, a 5-day one does not.
        self.assertNotEqual(wide_exit["exit_donchian_short"], long_channel["exit_donchian_short"])

    def test_long_only_turns_a_short_into_hold_without_touching_exits(self) -> None:
        snap = snapshot(daily_frame(300, rising=False, step=2.0))
        short = trend_signals(snap)["BTC"]
        long_only = trend_signals(snap, TrendLookbacks(long_only=True))["BTC"]
        self.assertEqual(short["signal"], "short")
        self.assertEqual(long_only["signal"], "hold")
        self.assertEqual(long_only["exit_long"], short["exit_long"])
        self.assertEqual(long_only["exit_short"], short["exit_short"])

    def test_ma_filter_zero_disables_the_direction_filter(self) -> None:
        snap = snapshot(rally_below_ma_frame())
        filtered = trend_signals(snap)["BTC"]
        unfiltered = trend_signals(snap, TrendLookbacks(ma_filter=0))["BTC"]
        self.assertNotEqual(filtered["signal"], "long", "the 200-day filter must block this breakout")
        self.assertEqual(unfiltered["signal"], "long", "with the filter off the breakout counts")

    def test_unusable_lookbacks_fail_closed(self) -> None:
        for bad in ({"entry": 0}, {"exit": 0}, {"ma_filter": -1}):
            with self.assertRaises(ValueError):
                TrendLookbacks(**bad)


class GridEnableTest(unittest.TestCase):
    def test_an_absent_key_means_enabled(self) -> None:
        eng = engine(config_with())
        self.assertTrue(all(eng._grid_enabled(coin) for coin in COINS))

    def test_an_engine_without_a_config_is_enabled(self) -> None:
        self.assertTrue(engine()._grid_enabled("SOL"))

    def test_the_switch_is_read_per_coin(self) -> None:
        eng = engine(config_with(sol_enabled=False))
        self.assertTrue(eng._grid_enabled("BTC"))
        self.assertTrue(eng._grid_enabled("ETH"))
        self.assertFalse(eng._grid_enabled("SOL"))

    def test_a_disabled_coin_is_not_deployable(self) -> None:
        eng = engine(config_with(sol_enabled=False))
        for coin in COINS:
            eng.grid_signal_cache[coin] = {"deploy": True}
        self.assertEqual(sorted(eng._deployable_grid_signals()), ["BTC", "ETH"])

    def test_a_disabled_grid_signal_is_recorded_but_unusable(self) -> None:
        """It keeps its features so the log and dashboard still show what it would have done."""
        eng = engine(config_with(sol_enabled=False))
        marked = eng._apply_grid_admission("SOL", {"deploy": True, "rng72": 0.04})
        self.assertFalse(marked["deploy"])
        self.assertEqual(marked["reason"], "grid_disabled_by_config")
        self.assertEqual(marked["rng72"], 0.04)
        self.assertTrue(eng._apply_grid_admission("BTC", {"deploy": True})["deploy"])

    def test_a_disabled_coin_cannot_start_a_grid_called_directly(self) -> None:
        eng = engine(config_with(sol_enabled=False))
        eng._stop_trend = Mock()
        eng._start_grid("SOL", {"deploy": True, "scheduled_utc": NOW.isoformat()})
        self.assertIsNone(eng.grid_leg)
        self.assertEqual(eng.grid_signal_cache["SOL"]["reason"], "grid_disabled_by_config")
        eng._stop_trend.assert_not_called()

    def test_a_disabled_coin_cannot_preempt_an_active_trend(self) -> None:
        eng = engine(config_with(sol_enabled=False))
        eng.trend_leg = TrendLeg("BTC", SIDE_BUY, 1.0, 100.0, 90.0, 400.0, NOW - timedelta(minutes=2))
        eng._stop_trend = Mock()
        eng._start_grid("SOL", {"deploy": True, "scheduled_utc": NOW.isoformat()})
        self.assertIsNotNone(eng.trend_leg)
        eng._stop_trend.assert_not_called()


class EngineLookbackWiringTest(unittest.TestCase):
    def test_the_engine_reads_the_lookbacks_from_the_config(self) -> None:
        eng = engine(config_with(entry_exit={
            "entry_donchian": 40, "exit_donchian": 10, "ma_filter": 50, "long_only": True,
        }))
        lb = eng._trend_lookbacks()
        self.assertEqual((lb.entry, lb.exit, lb.ma_filter, lb.long_only), (40, 10, 50, True))

    def test_defaults_apply_when_the_keys_are_absent(self) -> None:
        self.assertEqual(engine(config_with())._trend_lookbacks(), DEFAULT_TREND_LOOKBACKS)
        self.assertEqual(engine(config_with(entry_exit={}))._trend_lookbacks(), DEFAULT_TREND_LOOKBACKS)

    def test_an_unreadable_lookback_fails_closed(self) -> None:
        for bad in ({"entry_donchian": "twenty"}, {"ma_filter": None}):
            with self.assertRaises(ValueError):
                engine(config_with(entry_exit=bad))._trend_lookbacks()

    def test_a_config_lookback_reaches_the_signal_path(self) -> None:
        """The value the config names is the value `trend_signals` uses, end to end from the engine."""
        frame = spike_frame()
        snap = snapshot(frame)
        eng = engine(config_with(entry_exit={"entry_donchian": 3, "exit_donchian": 20, "ma_filter": 0}))
        from_engine = trend_signals(snap, eng._trend_lookbacks())["BTC"]
        frozen = trend_signals(snap)["BTC"]
        self.assertNotEqual(from_engine["entry_donchian"], frozen["entry_donchian"])
        self.assertNotEqual(from_engine["exit_donchian_short"], frozen["exit_donchian_short"])
        self.assertEqual(frozen["entry_donchian"], frame["high"].iloc[-21:-1].max())
        self.assertEqual(from_engine["entry_donchian"], frame["high"].iloc[-4:-1].max())


if __name__ == "__main__":
    unittest.main()
