from __future__ import annotations

import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from live_trading.signals import (
    _eth_semantic_percentiles,
    _lagged_rolling_percentile,
    eth_signal,
)
from live_trading.sol_model import LABEL_HORIZON, _split_training_frame, sol_signal


class SignalCausalityTests(unittest.TestCase):
    def test_sol_future_rows_cannot_change_historical_train_validation_split(self) -> None:
        starts = pd.date_range("2024-01-01", periods=180, freq="1D", tz="UTC")
        base = pd.DataFrame(
            {
                "start": starts,
                "year": starts.year,
                "calm": np.arange(len(starts)) % 2,
            }
        )
        cutoff = pd.Timestamp("2024-05-15T00:00:00Z")
        train_a, valid_a = _split_training_frame(base, cutoff, validation_sessions=20)

        future = pd.DataFrame(
            {
                "start": pd.date_range("2024-07-01", periods=30, freq="1D", tz="UTC"),
                "year": 2024,
                "calm": 1,
            }
        )
        mutated = pd.concat([base, future], ignore_index=True)
        train_b, valid_b = _split_training_frame(mutated, cutoff, validation_sessions=20)

        self.assertEqual(list(train_a["start"]), list(train_b["start"]))
        self.assertEqual(list(valid_a["start"]), list(valid_b["start"]))
        selected = pd.concat([train_a, valid_a], ignore_index=True)
        latest_label_close = pd.to_datetime(selected["start"], utc=True).max() + LABEL_HORIZON
        self.assertLessEqual(latest_label_close, cutoff)

    def test_eth_future_semantic_rows_do_not_change_historical_percentiles(self) -> None:
        cutoff = pd.Timestamp("2025-03-01T00:00:00Z")
        prior_starts = pd.date_range(end=cutoff - pd.Timedelta(days=1), periods=60, freq="1D", tz="UTC")
        prior = pd.DataFrame(
            {
                "start": prior_starts,
                "n_cross": np.linspace(5.0, 30.0, len(prior_starts)),
                "ch_slope": np.linspace(-0.02, 0.02, len(prior_starts)),
            }
        )
        raw = {"n_cross": 21.0, "ch_slope": -0.005}
        q_a = _eth_semantic_percentiles(prior, raw, cutoff)

        future = pd.DataFrame(
            {
                "start": [cutoff + pd.Timedelta(days=1), cutoff + pd.Timedelta(days=2)],
                "n_cross": [10000.0, -10000.0],
                "ch_slope": [1000.0, -1000.0],
            }
        )
        q_b = _eth_semantic_percentiles(pd.concat([prior, future], ignore_index=True), raw, cutoff)

        self.assertAlmostEqual(q_a[0], q_b[0])
        self.assertAlmostEqual(q_a[1], q_b[1])

    def test_eth_lagged_rank_matches_rolling_rank_shift(self) -> None:
        values = pd.Series(np.arange(1.0, 81.0))
        expected = values.rolling(52, min_periods=20).rank(pct=True).shift(1)
        for position in (19, 20, 51, 52, 79):
            with self.subTest(position=position):
                actual = _lagged_rolling_percentile(values.iloc[:position])
                expected_value = expected.iloc[position]
                if pd.isna(expected_value):
                    self.assertTrue(pd.isna(actual))
                else:
                    self.assertAlmostEqual(actual, expected_value)

    def test_eth_lagged_rank_keeps_nan_rows_in_row_window(self) -> None:
        values = pd.Series(np.arange(1.0, 61.0))
        values.iloc[10] = np.nan
        expected = values.rolling(52, min_periods=20).rank(pct=True).shift(1)
        actual = _lagged_rolling_percentile(values.iloc[:55])
        self.assertAlmostEqual(actual, expected.iloc[55])

    def test_eth_lagged_rank_does_not_use_current_raw_observation(self) -> None:
        cutoff = pd.Timestamp("2025-03-01T00:00:00Z")
        starts = pd.date_range(end=cutoff - pd.Timedelta(days=1), periods=60, freq="1D", tz="UTC")
        sem = pd.DataFrame(
            {
                "start": starts,
                "n_cross": np.linspace(5.0, 30.0, len(starts)),
                "ch_slope": np.linspace(-0.02, 0.02, len(starts)),
            }
        )
        q_a = _eth_semantic_percentiles(
            sem,
            {"n_cross": -10000.0, "ch_slope": 10000.0},
            cutoff,
        )
        q_b = _eth_semantic_percentiles(
            sem,
            {"n_cross": 10000.0, "ch_slope": -10000.0},
            cutoff,
        )
        self.assertEqual(q_a, q_b)

    def test_sol_high_probability_fails_closed_when_validation_edge_is_negative(self) -> None:
        class Model:
            def predict_proba(self, frame):
                return np.array([[0.1, 0.9]])

        artifact = {
            "model": Model(),
            "threshold": 0.7,
            "features": ["rng72"],
            "medians": {"rng72": 0.04},
            "as_of": "2026-05-15T16:00:00+00:00",
            "validation_cum": -0.0485,
        }
        with (
            patch("live_trading.sol_model.load_sol_model", return_value=artifact),
            patch("live_trading.sol_model.current_sol_feature_row", return_value={"rng72": 0.04}),
        ):
            result = sol_signal({"decision_time": pd.Timestamp("2026-05-15T16:00:00Z")})
        self.assertFalse(result["deploy"])
        self.assertFalse(result["validation_edge_ok"])
        self.assertEqual(result["reason"], "negative_validation_edge")

    def test_sol_positive_validation_edge_allows_probability_gate(self) -> None:
        class Model:
            def predict_proba(self, frame):
                return np.array([[0.1, 0.9]])

        artifact = {
            "model": Model(),
            "threshold": 0.7,
            "features": ["rng72"],
            "medians": {"rng72": 0.04},
            "as_of": "2026-05-15T16:00:00+00:00",
            "validation_cum": 0.012,
        }
        with (
            patch("live_trading.sol_model.load_sol_model", return_value=artifact),
            patch("live_trading.sol_model.current_sol_feature_row", return_value={"rng72": 0.04}),
        ):
            result = sol_signal({"decision_time": pd.Timestamp("2026-05-15T16:00:00Z")})
        self.assertTrue(result["deploy"])
        self.assertTrue(result["validation_edge_ok"])

    def test_eth_semantic_pass_ignores_range_gate_for_admission(self) -> None:
        idx = pd.date_range("2025-01-01", periods=300, freq="1h", tz="UTC")
        h1 = pd.DataFrame(
            {
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.0,
            },
            index=idx,
        )
        snap = {
            "ETH": {"klines_1h": h1},
            "decision_time": idx[-1] + pd.Timedelta(hours=1),
        }
        with (
            patch(
                "live_trading.signals._current_eth_range_features",
                return_value={"n_cross": 10.0, "ch_slope": -0.01},
            ),
            patch("live_trading.signals._load_eth_semantic_history", return_value=pd.DataFrame()),
            patch("live_trading.signals._eth_semantic_percentiles", return_value=(0.8, 0.2)),
            patch("live_trading.signals._rng72_from_hourly", return_value=0.08),
        ):
            result = eth_signal(snap)
        self.assertTrue(result["deploy"])
        self.assertFalse(result["range_compatible"])
        self.assertAlmostEqual(result["width"], 0.06)
        self.assertAlmostEqual(result["research_half_width_pct"], 0.06)
        self.assertNotIn("reason", result)


if __name__ == "__main__":
    unittest.main()
