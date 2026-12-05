from __future__ import annotations

import sqlite3
import unittest

import numpy as np

from analysis.engine import _risk_level_label, _trailing_vol_percentile
from tools.data_quality import _series_stats


class AnalysisAuditCorrectnessTests(unittest.TestCase):
    def test_risk_labels_increase_with_loss_severity(self) -> None:
        self.assertEqual(_risk_level_label(None), "低")
        self.assertEqual(_risk_level_label(-0.25), "低")
        self.assertEqual(_risk_level_label(-0.75), "中")
        self.assertEqual(_risk_level_label(-1.25), "高")

    def test_vol_percentile_ignores_history_before_trailing_window(self) -> None:
        bars7 = 4
        bars90 = 12
        trailing = np.array(
            [0.01, -0.01, 0.02, -0.02, 0.005, -0.005, 0.01, -0.01, 0.03, -0.03, 0.02, -0.02],
            dtype=float,
        )
        baseline = _trailing_vol_percentile(trailing, bars7, bars90)
        prefixed = _trailing_vol_percentile(
            np.concatenate([np.array([0.5, -0.5] * 20, dtype=float), trailing]),
            bars7,
            bars90,
        )
        self.assertEqual(prefixed, baseline)

    def test_missing_entire_expected_series_fails_coverage(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("CREATE TABLE funding(symbol TEXT, funding_time INTEGER)")
            conn.executemany(
                "INSERT INTO funding(symbol, funding_time) VALUES (?, ?)",
                [("BTCUSDT", 0), ("BTCUSDT", 28_800_000)],
            )
            stats = _series_stats(
                conn,
                "funding",
                "funding_time",
                "1=1",
                (),
                ("symbol",),
                0,
                28_800_000,
                0,
                {("BTCUSDT",), ("ETHUSDT",), ("SOLUSDT",)},
            )
        finally:
            conn.close()
        self.assertFalse(stats["required_window_covered"])
        self.assertEqual(
            stats["missing_expected_series"],
            [["ETHUSDT"], ["SOLUSDT"]],
        )

    def test_all_expected_series_can_cover_window(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("CREATE TABLE funding(symbol TEXT, funding_time INTEGER)")
            rows = []
            for symbol in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
                rows.extend([(symbol, 0), (symbol, 28_800_000)])
            conn.executemany("INSERT INTO funding(symbol, funding_time) VALUES (?, ?)", rows)
            stats = _series_stats(
                conn,
                "funding",
                "funding_time",
                "1=1",
                (),
                ("symbol",),
                0,
                28_800_000,
                0,
                {("BTCUSDT",), ("ETHUSDT",), ("SOLUSDT",)},
            )
        finally:
            conn.close()
        self.assertTrue(stats["required_window_covered"])
        self.assertEqual(stats["missing_expected_series"], [])


if __name__ == "__main__":
    unittest.main()
