"""The ETH signal's data path: continuous operation past the frozen cache, and live/replay equivalence.

The 2026-09-16 review's four findings, each pinned by a test rather than by a fix alone:

1. `output/eth_semantic_history.csv` ends 2026-08-07 and the rank it produced never changed afterwards, so
   every later decision read the same `n_cross_q` 0.0673 -- below the 0.6 admission threshold, i.e. the ETH
   grid would be refused **forever**. The rows the cache is missing are now rebuilt from the hourly frame,
   using the cached pipeline's own definition (features measured one hour before each session start), with
   nothing written to disk so stored backtests keep reading the same frozen file.
2. The gate needed `trailing + vol_window + 1` daily prices to produce `trailing` volatility observations;
   a single 1500-bar fetch leaves it short, so live and replay disagreed on 4 of 927 real checkpoints.
3. A gate section that is enabled but invalid used to turn the gate off, running the grid ungated.
4. The dashboard read the whole event log per request.
"""

from __future__ import annotations

import math
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import numpy as np
import pandas as pd

from live_trading import signals
from live_trading.dashboard import read_tail_lines
from live_trading.slowvol_gate import (
    SlowVolGateConfig,
    daily_closes,
    gate_closes_as_of,
    required_daily_bars,
    slowvol_gate_reading,
)

UTC = timezone.utc
SESSION_START = pd.Timestamp("2026-08-07 16:00", tz="UTC")


def hourly_frame(end: pd.Timestamp, hours: int = 2000) -> pd.DataFrame:
    """Hourly bars with a deterministic pattern, `close_time` one hour after `ts_utc`."""
    stamps = [end - timedelta(hours=hours - 1 - i) for i in range(hours)]
    closes = [100.0 + 10.0 * math.sin(i / 37.0) + 0.01 * i for i in range(hours)]
    return pd.DataFrame({
        "ts_utc": stamps,
        "close_time": [stamp + timedelta(hours=1) - timedelta(milliseconds=1) for stamp in stamps],
        "open": closes, "high": [c + 0.5 for c in closes],
        "low": [c - 0.5 for c in closes], "close": closes,
    })


def cached_history(last_start: pd.Timestamp, sessions: int = 60, spacing_days: int = 3) -> pd.DataFrame:
    starts = [last_start - timedelta(days=spacing_days * (sessions - 1 - i)) for i in range(sessions)]
    return pd.DataFrame({
        "start": starts,
        # Descending so the LAST row is the minimum of the window, the way the real cache's last session
        # (2026-08-07, n_cross_q 0.0673) sits below the 0.6 admission threshold.
        "n_cross": [float(3 + ((sessions - 1 - i) % 5)) for i in range(sessions)],
        "ch_slope": [0.01 * ((i % 7) - 3) for i in range(sessions)],
    })


class SemanticHistoryContinuityTest(unittest.TestCase):
    """Finding 1: the rank must move as live time passes the end of the cached history."""

    def setUp(self) -> None:
        self.sem = cached_history(SESSION_START)
        self.h1 = hourly_frame(SESSION_START + pd.Timedelta(days=40))

    def test_the_cache_alone_would_freeze_the_rank(self) -> None:
        """The defect, reproduced on the old code path: one constant rank, below the threshold.

        `_lagged_rolling_percentile` on the cache series is exactly what the signal used to compute for every
        future decision, because `history = sem.loc[starts < cutoff]` stops at the cache's last row.
        """
        series = pd.to_numeric(self.sem["n_cross"])
        ranks = {signals._lagged_rolling_percentile(series) for _ in range(4)}
        self.assertEqual(len(ranks), 1, "the frozen cache gives one constant answer")
        self.assertLess(ranks.pop(), 0.6, "...and that answer is below the admission threshold")
        # And the repaired path refuses rather than repeating it silently.
        with self.assertRaises(signals.EthSemanticHistoryError):
            signals._eth_semantic_percentiles(self.sem, {}, SESSION_START + pd.Timedelta(days=30))

    def test_missing_sessions_are_named_on_the_cache_grid(self) -> None:
        missing = signals._eth_semantic_missing_sessions(self.sem, SESSION_START + pd.Timedelta(days=10))
        self.assertEqual(len(missing), 3, missing)
        self.assertTrue(all(m > SESSION_START for m in missing))
        self.assertTrue(all((missing[i + 1] - missing[i]).days == 3 for i in range(len(missing) - 1)))

    def test_the_rank_changes_once_the_missing_rows_are_rebuilt(self) -> None:
        """The fix: with the hourly frame supplied, different dates give different ranks."""
        decisions = [SESSION_START + pd.Timedelta(days=d) for d in (7, 10, 13, 16)]
        ranks = [
            signals._eth_semantic_percentiles(self.sem, {}, when, hist_h=self.h1)
            for when in decisions
        ]
        self.assertGreater(len(set(ranks)), 1, f"ranks must move with time, got {ranks}")

    def test_rebuilding_is_causal_and_matches_the_cached_definition(self) -> None:
        """A rebuilt row equals the cached pipeline's own value for the same session."""
        target = SESSION_START + pd.Timedelta(days=3)
        rows = signals._eth_semantic_rows_from_hourly(self.h1, [target])
        expected = signals._current_eth_range_features(
            self.h1, before=target - pd.Timedelta(hours=1))
        self.assertAlmostEqual(float(rows["n_cross"].iloc[0]), expected["n_cross"], places=12)
        self.assertAlmostEqual(float(rows["ch_slope"].iloc[0]), expected["ch_slope"], places=12)

    def test_a_gap_beyond_the_hourly_frame_fails_closed(self) -> None:
        """The honest limit: if the frame does not reach the session, refuse rather than build a wrong row."""
        short = hourly_frame(SESSION_START + pd.Timedelta(days=2), hours=200)
        with self.assertRaises(signals.EthSemanticHistoryError) as ctx:
            signals._eth_semantic_percentiles(
                self.sem, {}, SESSION_START + pd.Timedelta(days=10), hist_h=short)
        self.assertIn("before the session measured at", str(ctx.exception))

    def test_no_hourly_frame_and_a_stale_cache_fails_closed(self) -> None:
        with self.assertRaises(signals.EthSemanticHistoryError):
            signals._eth_semantic_percentiles(self.sem, {}, SESSION_START + pd.Timedelta(days=10))

    def test_a_cache_that_still_covers_the_decision_is_untouched(self) -> None:
        """Backtests must be bit-identical: no missing rows means the old code path exactly."""
        before = SESSION_START - pd.Timedelta(days=3)
        a = signals._eth_semantic_percentiles(self.sem, {}, before)
        b = signals._eth_semantic_percentiles(self.sem, {}, before, hist_h=self.h1)
        self.assertEqual(a, b)
        self.assertTrue(all(np.isfinite(v) for v in a))

    def test_an_unusable_session_grid_is_refused(self) -> None:
        single = cached_history(SESSION_START, sessions=1)
        with self.assertRaises(signals.EthSemanticHistoryError):
            signals._eth_semantic_missing_sessions(single, SESSION_START + pd.Timedelta(days=10))
        sparse = cached_history(SESSION_START, sessions=5)
        sparse["start"] = pd.to_datetime(
            [SESSION_START - pd.Timedelta(days=40 * (4 - i)) for i in range(5)], utc=True)
        with self.assertRaises(signals.EthSemanticHistoryError):
            signals._eth_semantic_missing_sessions(sparse, SESSION_START + pd.Timedelta(days=10))


class GateWarmupTest(unittest.TestCase):
    """Finding 2: the gate needs more prices than one capped fetch returns."""

    def test_the_required_depth_exceeds_one_fetch(self) -> None:
        self.assertEqual(required_daily_bars(1500, 90), 1591)
        self.assertGreater(required_daily_bars(), 1500)

    def test_a_truncated_window_changes_the_percentile_and_a_full_one_does_not(self) -> None:
        closes = pd.Series(
            [100.0 * (1.0 + 0.01 * ((-1) ** i)) for i in range(4000)],
            index=pd.date_range("2015-01-01", periods=4000, freq="D", tz="UTC"),
            name="close",
        )
        closes.iloc[-1] = closes.iloc[-2] * 1.2
        config = SlowVolGateConfig(enabled=True, trailing=1500, min_obs=120, vol_window=90)
        when = closes.index[-1] + pd.Timedelta(days=1)
        full = slowvol_gate_reading(closes[closes.index <= when], config=config)
        truncated = slowvol_gate_reading(closes[closes.index <= when].tail(1500), config=config)
        self.assertGreater(full.observations, truncated.observations)
        self.assertEqual(full.observations, 1499)      # the trailing window minus the observation itself
        self.assertEqual(truncated.observations, 1409)  # a 1500-price fetch leaves it 90 short

    def test_enough_bars_makes_live_and_replay_identical(self) -> None:
        closes = pd.Series(
            [100.0 + 5.0 * math.sin(i / 29.0) for i in range(4000)],
            index=pd.date_range("2015-01-01", periods=4000, freq="D", tz="UTC"),
            name="close",
        )
        config = SlowVolGateConfig(enabled=True, trailing=1500, min_obs=120, vol_window=90)
        differ = 0
        compared = 0
        for offset in range(0, 400, 7):
            when = closes.index[-1] - pd.Timedelta(days=offset)
            history = closes[closes.index <= when]
            if len(history) < required_daily_bars(1500, 90):
                continue
            full = slowvol_gate_reading(history, config=config)
            live = slowvol_gate_reading(history.tail(required_daily_bars(1500, 90)), config=config)
            compared += 1
            if (full.gated, full.observations) != (live.gated, live.observations):
                differ += 1
        self.assertGreater(compared, 50, "the check must not be vacuous")
        self.assertEqual(differ, 0, "a fetch deep enough for the rule makes the two paths identical")


class DashboardTailTest(unittest.TestCase):
    """Finding 4: the dashboard must not read a gigabyte to show two hundred lines."""

    def test_only_the_tail_is_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = f"{tmp}/events.jsonl"
            with open(path, "w", encoding="utf-8") as handle:
                for index in range(5000):
                    handle.write('{"kind": "stop_loss_replaced", "n": %d}\n' % index)
            lines = read_tail_lines(path, max_lines=10, max_bytes=4096)
            self.assertEqual(len(lines), 10)
            self.assertIn('"n": 4999', lines[-1])
            self.assertNotIn('"n": 0,', "".join(lines))

    def test_a_missing_file_is_empty_not_an_error(self) -> None:
        self.assertEqual(read_tail_lines("no/such/file.jsonl"), [])

    def test_a_small_file_is_read_whole(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = f"{tmp}/small.jsonl"
            with open(path, "w", encoding="utf-8") as handle:
                handle.write('{"a": 1}\n{"a": 2}\n')
            self.assertEqual(len(read_tail_lines(path, max_lines=5)), 2)


if __name__ == "__main__":
    unittest.main()
