from __future__ import annotations

import unittest

from live_trading.shadow_replay import extract_actual_preemptions


class ShadowReplayTests(unittest.TestCase):
    def test_pairs_grid_priority_exit_with_same_time_grid_start(self) -> None:
        report = {
            "events": [
                {"time": "2026-01-01T00:00:00+00:00", "type": "trend_start", "coin": "ETH"},
                {
                    "time": "2026-01-02T00:00:00+00:00",
                    "type": "trend_stop",
                    "coin": "ETH",
                    "reason": "grid_signal_priority",
                },
                {"time": "2026-01-02T00:00:00+00:00", "type": "grid_risk_budget", "coin": "BTC"},
                {"time": "2026-01-02T00:00:00+00:00", "type": "grid_start", "coin": "BTC"},
            ]
        }
        pairs = extract_actual_preemptions(report)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["trend_start"]["coin"], "ETH")
        self.assertEqual(pairs[0]["grid_start"]["coin"], "BTC")

    def test_ignores_normal_trend_exit(self) -> None:
        report = {
            "events": [
                {"time": "2026-01-01T00:00:00+00:00", "type": "trend_start", "coin": "ETH"},
                {
                    "time": "2026-01-02T00:00:00+00:00",
                    "type": "trend_stop",
                    "coin": "ETH",
                    "reason": "trend_exit",
                },
                {"time": "2026-01-02T00:00:00+00:00", "type": "grid_start", "coin": "BTC"},
            ]
        }
        self.assertEqual(extract_actual_preemptions(report), [])


if __name__ == "__main__":
    unittest.main()
