"""The deployable ETH slow-volatility gate: the rule, its configuration, and its failure mode.

The gate used to be a precomputed CSV because the signal path only received hourly bars. `fetch_klines`
allows 1500 daily bars -- 4.1 years -- which is enough for the trailing-window percentile, so the flag is
now computed in-process from the same daily candles the system already reads. Two things have to hold for
that to be safe, and both are tested here rather than argued:

  1. **The rule is the measured rule.** `_gate_equivalence.py` compares the function's flags with
     `eth-slowvol-gate-trailing.csv`, day by day, over the CSV's whole 3,073-row range: 3,072 of 3,072
     comparable days agree, no gated day is missed, no extra day is gated. (The one non-comparable day is
     the CSV's first row, where its own `min_periods` boundary applies.) The NaN handling is deliberately
     the CSV's: `w[-1] > w[:-1]` averaged over the whole window, NaNs included. Dropping the NaNs reads a
     higher percentile and gates 63 extra days in 2018-2019.
  2. **It fails closed.** With the gate enabled and its history unavailable or unusable, the ETH grid does
     NOT deploy. A gate that cannot be evaluated must not silently run ungated -- the audit's F5 lesson.
"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from live_trading import signals
from live_trading.slowvol_gate import (
    SlowVolGateConfig,
    daily_closes,
    gate_closes_as_of,
    slowvol_gate_reading,
)

UTC = timezone.utc


def ramp_closes(rows: int = 400, *, last_return: float = 0.25) -> pd.Series:
    """Alternating +1 %/-1 % returns, with the final return set by the caller.

    The alternation makes the 90-day rolling volatility *exactly constant* before the last bar, so the
    percentile is decided by the last return alone: 0.25 puts the last observation above every prior one
    (gated, percentile 1.0), 0.0001 puts it just below all of them (not gated, percentile 0.0). A sine-wave
    price does not work here -- its rolling volatility oscillates enough to decide the percentile on its own.
    """
    index = pd.date_range("2024-01-01", periods=rows, freq="D", tz="UTC")
    returns = np.where(np.arange(rows) % 2 == 0, 0.01, -0.01)
    returns[-1] = last_return
    values = 100.0 * np.cumprod(1.0 + returns)
    return pd.Series(values, index=index, name="close")


def daily_frame(closes: pd.Series) -> pd.DataFrame:
    return pd.DataFrame({
        "ts_utc": closes.index,
        "open": closes.values, "high": closes.values + 1.0,
        "low": closes.values - 1.0, "close": closes.values,
    })


class SlowVolGateConfigTest(unittest.TestCase):
    def test_absent_section_means_off(self) -> None:
        self.assertFalse(SlowVolGateConfig.from_grid_config({}).enabled)
        self.assertFalse(SlowVolGateConfig.from_grid_config(None).enabled)

    def test_defaults_match_the_measured_form(self) -> None:
        cfg = SlowVolGateConfig.from_grid_config({"slowvol_gate": {"enabled": True}})
        self.assertEqual((cfg.trailing, cfg.min_obs, cfg.vol_window), (1500, 120, 90))
        self.assertAlmostEqual(cfg.quantile, 2 / 3)

    def test_unusable_settings_raise_rather_than_default_silently(self) -> None:
        for bad in (
            {"quantile": 1.5},
            {"quantile": 0.0},
            {"trailing": 1},
            {"vol_window": 1},
            {"min_obs": 5000},
            {"min_obs": 0},
        ):
            with self.assertRaises(ValueError, msg=f"{bad} must be rejected"):
                SlowVolGateConfig.from_grid_config({"slowvol_gate": bad})


class DailyClosesTest(unittest.TestCase):
    def test_reads_a_ts_utc_frame(self) -> None:
        frame = pd.DataFrame({
            "ts_utc": pd.to_datetime(["2024-01-03", "2024-01-01", "2024-01-02"], utc=True),
            "close": [3.0, 1.0, 2.0],
        })
        closes = daily_closes(frame)
        self.assertEqual(list(closes), [1.0, 2.0, 3.0])

    def test_duplicate_days_keep_the_last_so_perp_wins_over_spot(self) -> None:
        frame = pd.DataFrame({
            "ts_utc": pd.to_datetime(["2024-01-01", "2024-01-01"], utc=True),
            "close": [100.0, 200.0],
        })
        self.assertEqual(list(daily_closes(frame)), [200.0])

    def test_an_empty_frame_is_an_empty_series(self) -> None:
        self.assertTrue(daily_closes(None).empty)
        self.assertTrue(daily_closes(pd.DataFrame({"close": []})).empty)


class SlowVolGateReadingTest(unittest.TestCase):
    def test_a_spike_in_volatility_gates(self) -> None:
        reading = slowvol_gate_reading(
            ramp_closes(400, last_return=0.25),
            config=SlowVolGateConfig(enabled=True, trailing=200, min_obs=100),
        )
        self.assertTrue(reading.available)
        self.assertTrue(reading.gated)
        self.assertGreater(reading.percentile, 2 / 3)

    def test_a_quiet_last_day_does_not_gate(self) -> None:
        reading = slowvol_gate_reading(
            ramp_closes(400, last_return=0.0001),
            config=SlowVolGateConfig(enabled=True, trailing=200, min_obs=100),
        )
        self.assertTrue(reading.available)
        self.assertFalse(reading.gated)

    def test_too_little_history_is_unavailable_with_a_reason(self) -> None:
        reading = slowvol_gate_reading(
            ramp_closes(50),
            config=SlowVolGateConfig(enabled=True, trailing=200, min_obs=100),
        )
        self.assertFalse(reading.available)
        self.assertIsNone(reading.gated)
        self.assertEqual(reading.reason, "not_enough_daily_history")

    def test_a_short_window_falls_back_to_unavailable_not_to_a_guess(self) -> None:
        # 210 daily closes leave 119 finite volatility observations, one short of `min_obs`.
        reading = slowvol_gate_reading(
            ramp_closes(210),
            config=SlowVolGateConfig(enabled=True, trailing=1500, min_obs=120),
        )
        self.assertFalse(reading.available)
        self.assertEqual(reading.reason, "not_enough_observations_in_window")
        self.assertEqual(reading.observations, 119)

    def test_the_reported_date_is_the_last_observation(self) -> None:
        closes = ramp_closes(400)
        reading = slowvol_gate_reading(
            closes, config=SlowVolGateConfig(enabled=True, trailing=200, min_obs=100))
        self.assertEqual(reading.as_of, closes.index[-1].date().isoformat())


class EthSignalGateTest(unittest.TestCase):
    """End-to-end through `eth_signal`, which is what the engine actually calls."""

    def setUp(self) -> None:
        import datetime as dt

        self.daily = daily_frame(ramp_closes(400, last_return=0.25))
        # The decision sits 16:00 into the day after the last daily bar, which is the live shape: the
        # hourly series reaches the decision, the daily series stops one bar short of it.
        decision = pd.Timestamp(self.daily["ts_utc"].iloc[-1]) + pd.Timedelta(days=1, hours=16)
        rows = 480
        closes = [100.0 + (i % 24) * 0.1 for i in range(rows)]
        self.hourly = pd.DataFrame({
            "ts_utc": [decision - dt.timedelta(hours=rows - 1 - i) for i in range(rows)],
            "open": closes, "high": [c + 0.3 for c in closes],
            "low": [c - 0.3 for c in closes], "close": closes,
        })
        self.snap = {
            "ETH": {"klines_1h": self.hourly, "klines_1d": self.daily},
            "decision_time": decision,
        }
        from unittest import mock

        self._patchers = [
            mock.patch.object(signals, "_load_eth_semantic_history",
                              lambda: pd.DataFrame({"start": [pd.Timestamp("2020-01-01", tz="UTC")]})),
            mock.patch.object(signals, "_eth_semantic_percentiles", lambda *a, **k: (0.9, 0.1)),
        ]
        for patcher in self._patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def _gate(**overrides) -> dict:
        section = {"enabled": True, "trailing": 200, "min_obs": 100}
        section.update(overrides)
        return section

    def test_without_the_gate_section_the_signal_is_unchanged(self) -> None:
        result = signals.eth_signal(dict(self.snap))
        self.assertTrue(result["deploy"])
        self.assertIsNone(result["slowvol_gate"])

    def test_a_gated_day_suppresses_deployment_but_keeps_the_features(self) -> None:
        snap = dict(self.snap)
        snap["grid_slowvol_gate"] = self._gate()
        result = signals.eth_signal(snap)
        self.assertFalse(result["deploy"])
        self.assertIs(result["slowvol_gate"], True)
        self.assertTrue(result["slowvol_gate_available"])
        self.assertIsNotNone(result["slowvol_gate_pct"])

    def test_a_quiet_day_deploys_with_the_gate_recorded(self) -> None:
        snap = dict(self.snap)
        snap["grid_slowvol_gate"] = self._gate()
        snap["ETH"] = dict(self.snap["ETH"],
                           klines_1d=daily_frame(ramp_closes(400, last_return=0.0001)))
        result = signals.eth_signal(snap)
        self.assertTrue(result["deploy"])
        self.assertIs(result["slowvol_gate"], False)

    def test_an_unavailable_gate_fails_closed(self) -> None:
        snap = dict(self.snap)
        snap["grid_slowvol_gate"] = self._gate()
        snap["ETH"] = {"klines_1h": self.hourly}          # no daily history at all
        result = signals.eth_signal(snap)
        self.assertFalse(result["deploy"])
        self.assertEqual(result["reason"], "slowvol_gate_unavailable")
        self.assertTrue(result["slowvol_gate_note"])

    def test_a_malformed_section_refuses_to_deploy_rather_than_running_ungated(self) -> None:
        """An explicitly enabled gate with unusable settings must not silently disable itself.

        The first version of this test asserted `deploy is True` for exactly this input, which locked in the
        defect the 2026-09-16 review found: a typo in `quantile` turned the gate OFF and the ETH grid ran
        ungated -- the opposite of the fail-closed design.
        """
        snap = dict(self.snap)
        snap["grid_slowvol_gate"] = {"enabled": True, "quantile": 5.0}
        result = signals.eth_signal(snap)
        self.assertFalse(result["deploy"])
        self.assertEqual(result["reason"], "slowvol_gate_config_invalid")
        self.assertIn("quantile", result["slowvol_gate_note"])


class GateCausalityTest(unittest.TestCase):
    """The gate must read the last bar CLOSED at the decision, never the end of the frame.

    This is the defect the first end-to-end replay exposed: a decision on 2020-11-18 was gated with
    `as_of = 2023-01-01`, the end of the replay window, so every decision inherited one future value and the
    gate never fired (35 ETH grid legs where the gated arm has 22).
    """

    def setUp(self) -> None:
        self.closes = ramp_closes(300, last_return=0.25)
        self.frame = pd.DataFrame({
            "ts_utc": self.closes.index,
            "close_time": self.closes.index + pd.Timedelta(days=1) - pd.Timedelta(milliseconds=1),
            "open": self.closes.values, "high": self.closes.values + 1,
            "low": self.closes.values - 1, "close": self.closes.values,
        })

    def test_a_bar_still_forming_at_the_decision_is_excluded(self) -> None:
        decision = self.closes.index[100] + pd.Timedelta(hours=16)     # during day 100, after 00:00
        closes = gate_closes_as_of(self.frame, decision)
        self.assertEqual(closes.index[-1], self.closes.index[99],
                         "the gate may use day 99 and must not use the forming day 100")

    def test_the_whole_frame_is_used_when_the_decision_is_at_the_end(self) -> None:
        decision = self.closes.index[-1] + pd.Timedelta(days=1)
        closes = gate_closes_as_of(self.frame, decision)
        self.assertEqual(len(closes), len(self.closes))

    def test_a_frame_without_close_time_falls_back_to_open_plus_one_day(self) -> None:
        frame = self.frame.drop(columns=["close_time"])
        decision = self.closes.index[100] + pd.Timedelta(hours=16)
        closes = gate_closes_as_of(frame, decision)
        self.assertEqual(closes.index[-1], self.closes.index[99])

    def _reading(self, index: int) -> "object":
        config = SlowVolGateConfig(enabled=True, trailing=200, min_obs=100)
        decision = self.closes.index[index] + pd.Timedelta(hours=16)
        return slowvol_gate_reading(gate_closes_as_of(self.frame, decision), config=config)

    def test_the_reading_for_an_early_decision_does_not_carry_the_late_value(self) -> None:
        early = self._reading(250)
        late = slowvol_gate_reading(
            gate_closes_as_of(self.frame, self.closes.index[-1] + pd.Timedelta(days=1)),
            config=SlowVolGateConfig(enabled=True, trailing=200, min_obs=100))
        self.assertTrue(early.available)
        self.assertEqual(early.as_of, self.closes.index[249].date().isoformat())
        self.assertNotEqual(early.as_of, late.as_of)
        self.assertTrue(late.gated)
        self.assertFalse(early.gated, "the quiet part of the series must not inherit the late spike")


if __name__ == "__main__":
    unittest.main()
